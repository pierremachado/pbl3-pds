"""
morphe_protocol.py
===================
Protocolo binário Morphe-TCP entre o host (Python) e a FPGA (DE1-SoC HPS+FPGA).

Todos os inteiros do cabeçalho são em **network byte order (big-endian)**.
Payload de amostras também é big-endian (coerente com htonl/htons no C do HPS).

Formato da REQUISIÇÃO
---------------------
Cabeçalho (20 bytes):
    magic    : uint32  = 0x4D52504D  ('MRPM' — Morphe Request Protocol Message)
    version  : uint16  = 1
    opcode   : uint16  = 2 (FFT) | 3 (PING) | 7 (ADC) | 8 (ADC_CONTINUO)
    dtype    : uint16  = 1 (int32) | 2 (float32)
    flags    : uint16  = 0; no ADC, a palavra de configuracao do LTC2308
    n_x      : uint32  = comprimento do sinal; no ADC, numero de amostras
    n_h      : uint32  = 0 na FFT; no ADC, o divisor (fs = 50 MHz / n_h)

Payload:
    FFT   -> n_x int32 Q15.8 de x   (n_x = 1024, o tamanho do hardware)
    ADC   -> nenhum

Formato da RESPOSTA
-------------------
Cabeçalho (20 bytes):
    magic    : uint32 = 0x4D52504E  ('MRPN' — Morphe Response)
    version  : uint16 = 1
    opcode   : uint16 = (espelha o request)
    dtype    : uint16 = dtype da saída  (1 int32 | 2 float32)
    status   : uint16 = 0 OK; !=0 erro
    n_out    : uint32 = número de amostras de saída
    extra    : uint32 = na FFT: 0; no ADC: o divisor usado

Payload:
    FFT   -> n_out valores COMPLEXOS em float32 intercalados (re, im): total 8*n_out bytes
             (o campo dtype da resposta FFT será sempre 2=float32)
    ADC   -> n_out codigos int32 do conversor (ver aquisicao.py)

Em erro (status != 0) o payload é a mensagem UTF-8 do erro (n_out = número de bytes).
"""
from __future__ import annotations

import socket
import struct
import time
from dataclasses import dataclass

import numpy as np


# ---- constantes ------------------------------------------------------------

MAGIC_REQ  = 0x4D52504D   # 'MRPM'
MAGIC_RESP = 0x4D52504E   # 'MRPN'
VERSION    = 1

OP_FFT  = 2
OP_PING = 3   # descoberta de servico
OP_ADC  = 7   # captura do LTC2308 (adc_captura.v); n_h = divisor, flags = config
OP_ADC_CONTINUO = 8   # a mesma, sem limite de tamanho: resposta em blocos
OP_FIR  = 10  # filtro FIR em blocos sobre arquivo .wav na placa
OP_FIR_SIGNAL = 11  # filtro FIR em blocos sobre sinal int32 Q15.16 via TCP

# Modos do FIR enviados no campo flags do cabecalho (ver morphe_protocol.h).
FIR_MODO_SW    = 0   # le SW[9:7] da placa (on/off e janela)
FIR_MODO_RET   = 1   # Retangular (127 taps)
FIR_MODO_HAMM  = 2   # Hamming (253 taps)
FIR_MODO_BLACK = 3   # Blackman (379 taps)
FIR_MODO_HANN  = 4   # Hanning (253 taps)
FIR_MODO_OFF   = 5   # Bypass (sem filtrar)

FIR_MODO_NOMES = {
    FIR_MODO_SW:    "Switches da placa (SW[9:7])",
    FIR_MODO_RET:   "Retangular (127 taps)",
    FIR_MODO_HAMM:  "Hamming (253 taps)",
    FIR_MODO_BLACK: "Blackman (379 taps)",
    FIR_MODO_HANN:  "Hanning (253 taps)",
    FIR_MODO_OFF:   "Bypass / Desligado (OFF)",
}

# Estado de cada bloco da resposta do OP_ADC_CONTINUO (ver morphe_protocol.h).
ADC_BLOCO_SEGUE = 0
ADC_BLOCO_FIM = 1
ADC_BLOCO_PERDEU = 2
ADC_BLOCO_TIMEOUT = 3

DTYPE_INT32   = 1
DTYPE_FLOAT32 = 2

STATUS_OK = 0

DTYPE_NAMES = {DTYPE_INT32: "int32", DTYPE_FLOAT32: "float32"}
DTYPE_CODES = {"int32": DTYPE_INT32, "float32": DTYPE_FLOAT32}


def _np_dtype_be(code: int) -> np.dtype:
    """Retorna o dtype numpy BIG-ENDIAN correspondente ao código."""
    if code == DTYPE_INT32:
        return np.dtype(">i4")
    if code == DTYPE_FLOAT32:
        return np.dtype(">f4")
    raise ValueError(f"dtype desconhecido: {code}")


# ---- serialização ---------------------------------------------------------

def pack_samples(x: np.ndarray, dtype_code: int) -> bytes:
    """Empacota um array numpy em bytes big-endian."""
    be = _np_dtype_be(dtype_code)
    if dtype_code == DTYPE_INT32:
        clipped = np.clip(np.round(x), np.iinfo(np.int32).min, np.iinfo(np.int32).max)
        arr = clipped.astype(be)
    else:
        arr = x.astype(be)
    return arr.tobytes()


def unpack_samples(buf: bytes, n: int, dtype_code: int) -> np.ndarray:
    """Desempacota n amostras a partir de bytes big-endian -> numpy (host order)."""
    be = _np_dtype_be(dtype_code)
    arr = np.frombuffer(buf, dtype=be, count=n)
    # converte para native para o resto do app trabalhar confortavelmente
    native = ">f4" if dtype_code == DTYPE_FLOAT32 else ">i4"
    native_out = "<f8" if dtype_code == DTYPE_FLOAT32 else "<i8"
    # cast para float64/int64 pra facilitar manipulação downstream
    if dtype_code == DTYPE_FLOAT32:
        return arr.astype(np.float64)
    return arr.astype(np.int64)


def build_adc_request(n: int, divisor: int, config: int) -> bytes:
    """Constroi request ADC: so cabecalho, sem payload.

    n       : amostras a capturar (1..ADC_N_MAX)
    divisor : periodo de amostragem em ciclos de 50 MHz (fs = 50e6/divisor)
    config  : palavra de 6 bits do LTC2308 (S/D O/S S1 S0 UNI SLP), no campo
              flags do cabecalho. aquisicao.palavra_config() a monta.
    """
    return struct.pack(
        ">IHHHHII",
        MAGIC_REQ, VERSION, OP_ADC, DTYPE_INT32, int(config) & 0x3F,
        int(n), int(divisor),
    )


def build_adc_continuo_request(n_total: int, divisor: int, config: int) -> bytes:
    """Request da captura continua. n_total = 0: ate o cliente pedir parada
    (1 byte qualquer no mesmo socket). A resposta vem em blocos; quem a le e
    aquisicao.capturar_continuo()."""
    return struct.pack(
        ">IHHHHII",
        MAGIC_REQ, VERSION, OP_ADC_CONTINUO, DTYPE_INT32, int(config) & 0x3F,
        int(n_total), int(divisor),
    )


def escala_para_q1508(v: np.ndarray, folga: float = 0.98) -> float:
    """Fator que encosta o pico de `v` no teto do Q15.8, com folga.

    Base da normalizacao dos dois caminhos. Devolve 1.0 para entrada
    identicamente nula, que nao tem pico para encostar em nada.
    """
    import dsp_core as dsp
    v = np.asarray(v)
    pico = float(np.max(np.abs(np.concatenate([np.real(v).ravel(),
                                               np.imag(v).ravel()]))))
    if pico <= 0.0:
        return 1.0
    return folga * dsp.FFT_Q_MAX_FLOAT / pico


def build_fft_request(x_float: np.ndarray, *,
                      normalizar: bool = True,
                      scale: "float | None" = None) -> "tuple[bytes, float]":
    """Constroi request FFT. SEMPRE codifica em Q15.8.

    Devolve (payload, escala_usada). O chamador PRECISA passar a escala
    para decode_fft_response, que a desfaz.

    O formato Q15.8 e uma caracteristica do hardware FFT da Morphe, nao
    uma escolha do usuario. A codificacao ocorre no cliente, gerando um
    array int32 com 24 bits uteis e sign-extension nos 8 bits altos
    (formato esperado pela SRAM da FPGA, que usa num[23:0] e ignora os
    bits altos).

    `normalizar` (padrao True) multiplica x[n] para encostar no teto da
    faixa antes de quantizar, e a escala e desfeita na volta. A conta e
    exata -- a DFT e linear, entao DFT(s*x)/s = DFT(x) -- e o que muda e
    so o erro de quantizacao, que cai por s. Medido na placa: 6,02 dB por
    bit de faixa recuperado, ate o teto de ~92 dB do IP. Um sinal de
    amplitude 3 numa faixa que vai a 32768 desperdica ~13 bits.

    Com normalizar=False vale o comportamento antigo: x[n] vai como esta
    e valores fora de [-32768, +32767.996] SATURAM silenciosamente. Serve
    para reproduzir medidas antigas e para ver a diferenca na tela.

    `scale` fixa a escala na mao e ignora `normalizar`.

    Ver docs/PRECISAO-NUMERICA.md para os numeros medidos.
    """
    # Importacao tardia para evitar ciclo entre dsp_core e morphe_protocol
    import dsp_core as dsp

    if scale is None:
        scale = escala_para_q1508(x_float) if normalizar else 1.0
    encoded = dsp.fft_q1508_encode(np.asarray(x_float) * scale)

    hdr = struct.pack(
        ">IHHHHII",
        MAGIC_REQ, VERSION, OP_FFT, DTYPE_INT32, 0,
        len(encoded), 0,
    )
    # encoded ja e int32; serializa em big-endian
    return hdr + encoded.astype(">i4").tobytes(), float(scale)


def build_ping_request() -> bytes:
    """Request de descoberta -- so cabecalho, sem payload.
    dtype=0 (ignorado para PING), n_x=n_h=0."""
    return struct.pack(
        ">IHHHHII",
        MAGIC_REQ, VERSION, OP_PING, 0, 0,
        0, 0,
    )


def build_fir_wav_request(in_path: str, fc_hz: int = 3725,
                          modo: int = FIR_MODO_SW) -> bytes:
    """Request do FIR sobre arquivo .wav ja existente na placa (OP_FIR = 10).

    in_path : caminho do arquivo .wav no filesystem do HPS da placa
    fc_hz   : frequencia de corte em Hz (0 = padrao do servidor)
    modo    : 0=SW[2:0], 1=Retangular, 2=Hamming, 3=Blackman, 4=Hanning, 5=OFF
    """
    path_bytes = in_path.encode("utf-8")
    if not path_bytes:
        raise ValueError("Caminho do arquivo .wav na placa nao pode ser vazio")
    if not (0 <= int(modo) <= FIR_MODO_OFF):
        raise ValueError(f"Modo FIR invalido: {modo}")
    hdr = struct.pack(
        ">IHHHHII",
        MAGIC_REQ, VERSION, OP_FIR, DTYPE_INT32, int(modo),
        len(path_bytes), int(fc_hz),
    )
    return hdr + path_bytes


def build_fir_signal_request(x_q: np.ndarray, fs_hz: int, fc_hz: int = 3725,
                             modo: int = FIR_MODO_SW) -> bytes:
    """Request do FIR sobre sinal Q15.16 enviado via TCP (OP_FIR_SIGNAL = 11).

    x_q   : amostras inteiras em Q15.16 (int32/int64)
    fs_hz : frequencia de amostragem do sinal em Hz (> 0)
    fc_hz : frequencia de corte em Hz (0 = padrao do servidor; < fs_hz / 2)
    modo  : 0=SW[2:0], 1=Retangular, 2=Hamming, 3=Blackman, 4=Hanning, 5=OFF
    """
    x_arr = np.asarray(x_q)
    if x_arr.size == 0:
        raise ValueError("Sinal de entrada vazio")
    if int(fs_hz) <= 0:
        raise ValueError(f"fs_hz deve ser > 0 (veio {fs_hz})")
    if not (0 <= int(modo) <= FIR_MODO_OFF):
        raise ValueError(f"Modo FIR invalido: {modo}")
    hdr = struct.pack(
        ">IHHHHII",
        MAGIC_REQ, VERSION, OP_FIR_SIGNAL, DTYPE_INT32, int(modo),
        int(x_arr.size), int(fc_hz),
    )
    fs_be = struct.pack(">I", int(fs_hz))
    return hdr + fs_be + pack_samples(x_arr, DTYPE_INT32)


@dataclass
class Response:
    opcode: int
    dtype_code: int
    status: int
    n_out: int
    payload: bytes
    extra: int = 0   # reservado; no ADC, o divisor usado

    @property
    def ok(self) -> bool:
        return self.status == STATUS_OK


def parse_response_header(hdr: bytes) -> tuple[int, int, int, int, int]:
    if len(hdr) != 20:
        raise ValueError(f"cabeçalho de resposta deve ter 20 bytes, veio {len(hdr)}")
    magic, version, opcode, dtype_code, status, n_out, _extra = struct.unpack(
        ">IHHHHII", hdr
    )
    if magic != MAGIC_RESP:
        raise ValueError(f"magic de resposta inválido: 0x{magic:08X}")
    if version != VERSION:
        raise ValueError(f"versão incompatível: {version}")
    return opcode, dtype_code, status, n_out, _extra


RESP_HEADER_SIZE = 20


# ---- cliente TCP ----------------------------------------------------------

class TcpClient:
    """Cliente simples: abre conexão, envia request, lê response e fecha."""

    def __init__(self, host: str, port: int, timeout: float = 10.0):
        self.host = host
        self.port = port
        self.timeout = timeout

    def _send_all(self, sock: socket.socket, data: bytes) -> None:
        view = memoryview(data)
        total = 0
        while total < len(view):
            n = sock.send(view[total:])
            if n == 0:
                raise ConnectionError("conexão fechada durante send")
            total += n

    def _recv_exact(self, sock: socket.socket, n: int) -> bytes:
        buf = bytearray()
        while len(buf) < n:
            chunk = sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError(
                    f"conexão fechada esperando {n} bytes (recebeu {len(buf)})"
                )
            buf.extend(chunk)
        return bytes(buf)

    def request(self, payload: bytes) -> Response:
        """Envia um request completo e retorna a Response."""
        with socket.create_connection((self.host, self.port), timeout=self.timeout) as s:
            # Nagle costuma atrapalhar mensagens curtas em DSP; desliga.
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self._send_all(s, payload)

            hdr = self._recv_exact(s, RESP_HEADER_SIZE)
            opcode, dtype_code, status, n_out, extra = parse_response_header(hdr)

            # tamanho do payload depende da operação
            if status != STATUS_OK:
                body_size = n_out  # mensagem de erro em bytes
            elif opcode == OP_FFT:
                body_size = n_out * 8  # float32 complex = 8 bytes por amostra
            elif opcode in (OP_PING, OP_FIR):
                body_size = n_out  # texto UTF-8 em bytes (PING ou caminho salvo no FIR)
            else:
                body_size = n_out * (4 if dtype_code in (DTYPE_INT32, DTYPE_FLOAT32) else 0)

            body = self._recv_exact(s, body_size) if body_size > 0 else b""

        return Response(opcode=opcode, dtype_code=dtype_code,
                        status=status, n_out=n_out, payload=body, extra=extra)


# ---- decodificadores de alto nível ----------------------------------------

def decode_adc_response(resp: Response) -> tuple[np.ndarray, int]:
    """Decodifica resposta do ADC: (codigos do conversor, divisor usado).

    Os codigos sao inteiros com sinal: 0..4095 em modo unipolar e
    -2048..2047 em bipolar (o servidor ja estendeu o sinal). 1 codigo = 1 mV.
    """
    if not resp.ok:
        raise RuntimeError(f"erro do servidor: {resp.payload.decode('utf-8', 'replace')}")
    if resp.opcode != OP_ADC:
        raise ValueError(f"esperado opcode ADC, veio {resp.opcode}")
    arr = np.frombuffer(resp.payload, dtype=">i4", count=resp.n_out)
    return arr.astype(np.int64), int(resp.extra)


def decode_fft_response(resp: Response, scale: float = 1.0) -> np.ndarray:
    """Decodifica X[k] e desfaz a escala usada no request.

    `scale` e o segundo valor devolvido por build_fft_request. O padrao
    1.0 cobre quem nao normalizou.
    """
    if not resp.ok:
        raise RuntimeError(f"erro do servidor: {resp.payload.decode('utf-8', 'replace')}")
    if resp.opcode != OP_FFT:
        raise ValueError(f"esperado opcode FFT, veio {resp.opcode}")
    if scale == 0.0:
        raise ValueError("escala zero: o request nao pode ser desfeito")
    interleaved = np.frombuffer(resp.payload, dtype=">f4", count=2 * resp.n_out)
    interleaved = interleaved.astype(np.float32)
    re = interleaved[0::2].astype(np.float64)
    im = interleaved[1::2].astype(np.float64)
    return (re + 1j * im) / scale


def decode_fir_wav_response(resp: Response) -> tuple[str, int]:
    """Decodifica resposta de OP_FIR: (caminho_saida_na_placa, modo_efetivo)."""
    if not resp.ok:
        raise RuntimeError(f"erro do servidor: {resp.payload.decode('utf-8', 'replace')}")
    if resp.opcode != OP_FIR:
        raise ValueError(f"esperado opcode FIR, veio {resp.opcode}")
    out_path = resp.payload.decode("utf-8", "replace")
    return out_path, int(resp.extra)


def decode_fir_signal_response(resp: Response) -> tuple[np.ndarray, int]:
    """Decodifica resposta de OP_FIR_SIGNAL: (y_q1516 int64, modo_efetivo)."""
    if not resp.ok:
        raise RuntimeError(f"erro do servidor: {resp.payload.decode('utf-8', 'replace')}")
    if resp.opcode != OP_FIR_SIGNAL:
        raise ValueError(f"esperado opcode FIR_SIGNAL, veio {resp.opcode}")
    be = _np_dtype_be(resp.dtype_code)
    arr = np.frombuffer(resp.payload, dtype=be, count=resp.n_out).astype(np.int64)
    return arr, int(resp.extra)


# ---- descoberta de servidores na rede local -------------------------------
#
# A funcao discover_servers() faz um TCP-scan paralelo nas sub-redes /24
# informadas, e em cada IP que aceitar conexao envia um OP_PING. Quem
# responder com magic correto e payload "service=morphe" e listado.
#
# Tambem ha helpers para descobrir o IP local (truque do socket UDP "fantasma")
# e montar a lista de sub-redes baseada no /16 detectado.

import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import field
from typing import Callable, Iterable


def decode_ping_response(resp: Response) -> dict:
    """Le a resposta de OP_PING e retorna um dict com os metadados.

    Levanta RuntimeError em status != OK ou em payload mal-formado.
    """
    if not resp.ok:
        raise RuntimeError(
            f"erro do servidor: {resp.payload.decode('utf-8', 'replace')}")
    if resp.opcode != OP_PING:
        raise ValueError(f"esperado opcode PING, veio {resp.opcode}")
    text = resp.payload.decode("utf-8", "replace")
    info: dict = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, _, val = line.partition("=")
        info[key.strip()] = val.strip()
    if info.get("service") != "morphe":
        raise RuntimeError(
            f"resposta nao identifica servico morphe: service={info.get('service')!r}"
        )
    return info


@dataclass
class ServerInfo:
    """Resultado de uma descoberta bem-sucedida."""
    ip: str
    port: int
    info: dict   # chaves: service, version, hostname, fft_n, ...

    @property
    def hostname(self) -> str:
        return self.info.get("hostname", "?")

    @property
    def fft_n(self) -> str:
        return self.info.get("fft_n", "?")

    @property
    def adc_n_max(self) -> str:
        return self.info.get("adc_n_max", "?")

    @property
    def fir_n_samples(self) -> str:
        return self.info.get("fir_n_samples", "0")

    @property
    def version(self) -> str:
        return self.info.get("version", "?")

    @property
    def preparada(self) -> bool:
        """True se o morphe-up.sh já programou o bitstream do Morphe nesta placa.

        Uma placa recém-ligada responde ao PING (o servidor sobe no boot) mas
        ainda carrega o bitstream de fábrica, e qualquer operação nela
        travaria o barramento do HPS. Servidores anteriores a 21/09/2026 não
        mandam o campo; para eles assume-se preparada, como sempre foi.
        """
        return self.info.get("fpga_preparada", "1") != "0"


# ---------------------------------------------------------------------------
# Porta de estado (UDP, porta TCP + 1)
# ---------------------------------------------------------------------------
#
# O servidor atende uma conexao por vez, entao uma placa ocupada nao responde
# nem ao OP_PING ate terminar. Desde 28/09/2026 ele tem uma thread que responde
# por UDP, na hora, o que esta fazendo. Servidores anteriores nao respondem:
# consultar_estado devolve None e quem chama cai no metodo antigo.

ESTADO_PEDIDO = b"MRPS?"

NOMES_OPERACAO = {
    "fft": "FFT", "adc": "captura do ADC", "adc_continuo": "captura contínua do ADC",
    "fir": "filtro FIR (.wav)", "fir_sinal": "filtro FIR (sinal)",
}


@dataclass
class EstadoPlaca:
    """O que a porta de estado respondeu, mais o tempo da resposta."""
    ip: str
    info: dict
    rtt_s: float

    @property
    def ocupada(self) -> bool:
        return self.info.get("estado") == "ocupada"

    @property
    def operacao(self) -> str:
        op = self.info.get("operacao", "")
        return NOMES_OPERACAO.get(op, op)

    @property
    def ha_s(self) -> float:
        return int(self.info.get("ha_ms", "0") or 0) / 1000.0

    @property
    def clientes_recentes(self) -> int:
        return int(self.info.get("clientes_recentes", "0") or 0)

    @property
    def preparada(self) -> bool:
        return self.info.get("fpga_preparada", "1") != "0"

    @property
    def hostname(self) -> str:
        return self.info.get("hostname", "?")

    def descricao(self) -> str:
        """Uma linha para a interface: 'livre, 2 alunos no último minuto'."""
        if not self.preparada:
            return "ligada, mas a FPGA não foi preparada (rode ./morphe-up.sh)"
        n = self.clientes_recentes
        uso = ("ninguém no último minuto" if n == 0 else
               "1 computador no último minuto" if n == 1 else
               f"{n} computadores no último minuto")
        if self.ocupada:
            ha = f"{self.ha_s:.1f}".replace(".", ",")
            return f"ocupada: {self.operacao} há {ha} s · {uso}"
        return f"livre · {uso}"


def consultar_estado(host: str, porta_tcp: int = 5000,
                     timeout: float = 0.5) -> EstadoPlaca | None:
    """Pergunta a placa, por UDP, o que ela esta fazendo. Nao toca a FPGA e
    nao entra na fila do servidor. None = sem resposta (placa fora do ar ou
    servidor anterior a porta de estado)."""
    t0 = time.monotonic()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(ESTADO_PEDIDO, (host, porta_tcp + 1))
            dados, _ = s.recvfrom(2048)
    except OSError:
        return None
    return _estado_de(dados, host, time.monotonic() - t0)


def _estado_de(dados: bytes, ip: str, rtt_s: float) -> EstadoPlaca | None:
    info: dict = {}
    for linha in dados.decode("utf-8", "replace").splitlines():
        chave, sep, valor = linha.partition("=")
        if sep:
            info[chave.strip()] = valor.strip()
    if info.get("service") != "morphe-status":
        return None
    return EstadoPlaca(ip=ip, info=info, rtt_s=rtt_s)


def descobrir_placas(porta_tcp: int = 5000,
                     timeout: float = 1.0) -> list[EstadoPlaca]:
    """Todas as placas da rede, por UM pedido de broadcast à porta de estado.

    Cada servidor escuta a porta de estado em INADDR_ANY, e no Linux isso
    recebe broadcast também: o pedido vai para a rede inteira e cada placa
    responde ao remetente com o IP e o hostname dela. Medido na estação em
    30/09/2026: as duas placas responderam a 172.16.255.255. É o que torna o
    IP da placa irrelevante -- ele pode mudar por DHCP à vontade.

    Vai para dois destinos: o broadcast do /16 do laboratório, deduzido do IP
    deste computador, e 255.255.255.255, para o caso de a máscara ser outra.
    Lista vazia = nenhuma resposta (rede que bloqueia broadcast, ou servidores
    anteriores a 28/09/2026); quem chama cai na varredura.
    """
    destinos = ["255.255.255.255"]
    local = get_local_ip()
    if local:
        partes = local.split(".")
        destinos.insert(0, f"{partes[0]}.{partes[1]}.255.255")

    achadas: dict[str, EstadoPlaca] = {}
    t0 = time.monotonic()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            for destino in destinos:
                try:
                    s.sendto(ESTADO_PEDIDO, (destino, porta_tcp + 1))
                except OSError:
                    pass
            # Ouve até o prazo acabar: não há como saber quantas vão responder.
            while True:
                resta = timeout - (time.monotonic() - t0)
                if resta <= 0:
                    break
                s.settimeout(resta)
                try:
                    dados, (ip, _) = s.recvfrom(2048)
                except (socket.timeout, TimeoutError):
                    break
                e = _estado_de(dados, ip, time.monotonic() - t0)
                if e is not None and ip not in achadas:
                    achadas[ip] = e
    except OSError:
        pass
    return sorted(achadas.values(), key=lambda e: e.hostname)


def get_local_ip() -> str | None:
    """Descobre o IP da interface ativa abrindo um socket UDP "fantasma".

    Nao envia nenhum pacote (UDP nao requer handshake); o sistema operacional
    decide qual rota seria usada para alcancar o destino e o socket fica
    bound nesse IP. Funciona offline.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.5)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            return ip if ip and ip != "0.0.0.0" else None
    except OSError:
        return None


def detect_subnets(third_octets: Iterable[int] = (101, 102, 103),
                   fallback_prefix: str = "172.16") -> list[str]:
    """Detecta o /16 da interface local e devolve uma lista de /24 com os
    terceiros octetos especificados.

    Exemplo: se a interface local for 172.16.50.7, retorna
        ['172.16.101.0/24', '172.16.102.0/24', '172.16.103.0/24']

    Se nao conseguir detectar, usa fallback_prefix.
    """
    ip = get_local_ip()
    if ip is None:
        prefix = fallback_prefix
    else:
        parts = ip.split(".")
        if len(parts) >= 2:
            prefix = f"{parts[0]}.{parts[1]}"
        else:
            prefix = fallback_prefix
    return [f"{prefix}.{int(o)}.0/24" for o in third_octets]


def subredes_provaveis(ip_conhecido: str | None = None,
                       third_octets: Iterable[int] = (101, 102, 103),
                       fallback_prefix: str = "172.16") -> list[str]:
    """Ordem de busca: o /24 da placa conhecida, o /24 da própria estação, e
    só então os /24 históricos do laboratório.

    A rede do laboratório é /16 — 65 mil endereços, minutos de varredura — e as
    placas pegam IP por DHCP: a mesma placa já foi vista em 172.16.103.226 e em
    172.16.230.24. Fixar a lista em 101/102/103, como era antes, fazia a busca
    passar longe dela. Aqui a varredura começa pelo que tem chance real.

    Isto é um paliativo: uma placa que apareça num /24 nunca visto continua
    invisível. Desde 30/09/2026 quem procura usa primeiro descobrir_placas()
    (broadcast à porta de estado, sem depender de IP nenhum); esta varredura
    ficou para a rede que bloquear broadcast.
    """
    ordem: list[str] = []

    def junta(sub: str) -> None:
        if sub not in ordem:
            ordem.append(sub)

    for ip in (ip_conhecido, get_local_ip()):
        if not ip:
            continue
        partes = ip.split(".")
        if len(partes) == 4:
            junta(f"{partes[0]}.{partes[1]}.{partes[2]}.0/24")

    for sub in detect_subnets(third_octets, fallback_prefix):
        junta(sub)

    return ordem


def _enum_ips(subnet: str) -> list[str]:
    """Expande um /24 em uma lista de 254 IPs (.1 a .254). Aceita 'a.b.c.0/24'
    ou 'a.b.c.0' (sem mascara, assume /24). Para outras mascaras, retorna []."""
    if "/" in subnet:
        net, _, mask = subnet.partition("/")
        if mask.strip() != "24":
            return []
    else:
        net = subnet
    parts = net.split(".")
    if len(parts) != 4:
        return []
    base = ".".join(parts[:3])
    return [f"{base}.{i}" for i in range(1, 255)]


def _try_ping(ip: str, port: int, connect_timeout: float,
              read_timeout: float) -> ServerInfo | None:
    """Tenta uma conexao TCP+OP_PING contra um host. Retorna ServerInfo
    se for um servidor Morphe; None caso contrario. Nao levanta excecoes."""
    try:
        with socket.create_connection((ip, port),
                                      timeout=connect_timeout) as s:
            s.settimeout(read_timeout)
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.sendall(build_ping_request())

            # Le os 20 bytes de header
            hdr = b""
            while len(hdr) < RESP_HEADER_SIZE:
                chunk = s.recv(RESP_HEADER_SIZE - len(hdr))
                if not chunk:
                    return None
                hdr += chunk

            try:
                opcode, dtype_code, status, n_out, _ = parse_response_header(hdr)
            except ValueError:
                return None  # nao e Morphe

            if status != STATUS_OK or opcode != OP_PING:
                return None

            # Le payload (texto)
            body = b""
            while len(body) < n_out:
                chunk = s.recv(n_out - len(body))
                if not chunk:
                    return None
                body += chunk

            resp = Response(opcode=opcode, dtype_code=dtype_code,
                            status=status, n_out=n_out, payload=body)
            try:
                info = decode_ping_response(resp)
            except (RuntimeError, ValueError):
                return None
            return ServerInfo(ip=ip, port=port, info=info)

    except (OSError, socket.timeout):
        return None


def discover_servers(
    subnets: Iterable[str],
    port: int = 5000,
    connect_timeout: float = 0.3,
    read_timeout: float = 0.5,
    max_workers: int = 64,
    on_found: Callable[[ServerInfo], None] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
    stop_on_first: bool = False,
) -> list[ServerInfo]:
    """Faz scan TCP+PING em paralelo nas sub-redes informadas.

    Parametros:
        subnets: iteravel de strings 'a.b.c.0/24' (a mascara e exigida).
        port: porta TCP do servidor (default 5000).
        connect_timeout: timeout do TCP connect, em segundos.
        read_timeout: timeout para receber a resposta do PING.
        max_workers: quantidade de threads paralelas no pool.
        on_found: callback opcional, chamado de dentro do worker quando
            um servidor e encontrado. NAO use para tocar Tk diretamente
            (use Tk.after no chamador).
        on_progress: callback opcional (done, total) chamado a cada IP
            verificado. Mesmo cuidado com Tk.
        cancel_event: se setado, novos workers param de submeter trabalho
            e a funcao retorna assim que os jobs em curso terminam.
        stop_on_first: se True, retorna no primeiro servidor encontrado
            e cancela os demais futuros pendentes (modo "autoconnect").

    Retorna lista de ServerInfo encontrados.
    """
    targets: list[str] = []
    for sub in subnets:
        targets.extend(_enum_ips(sub))
    total = len(targets)
    found: list[ServerInfo] = []
    done = 0

    if total == 0:
        return found

    cancel_event = cancel_event or threading.Event()

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        future_to_ip = {}
        for ip in targets:
            if cancel_event.is_set():
                break
            fut = ex.submit(_try_ping, ip, port, connect_timeout, read_timeout)
            future_to_ip[fut] = ip

        for fut in as_completed(future_to_ip):
            done += 1
            if on_progress is not None:
                try:
                    on_progress(done, total)
                except Exception:
                    pass
            if cancel_event.is_set():
                # nao processa o resultado, apenas conta; futuros pendentes
                # vao terminar pelo timeout naturalmente
                continue
            try:
                result = fut.result()
            except Exception:
                result = None
            if result is not None:
                found.append(result)
                if on_found is not None:
                    try:
                        on_found(result)
                    except Exception:
                        pass
                if stop_on_first:
                    # Cancela futuros que ainda nao iniciaram. Os que ja
                    # estao rodando vao terminar rapido pelo timeout.
                    cancel_event.set()
                    for f in future_to_ip:
                        if not f.running() and not f.done():
                            f.cancel()
                    break

    return found

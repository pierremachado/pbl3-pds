"""
fir_core.py — lógica pura (sem Tkinter) do filtro FIR passa-baixas em Q15.16.

Espelha exatamente a aritmética do hardware FIR.v (acumulador de 80 bits,
shift aritmético >>> 16 e saturação Q15.16) e a geração de coeficientes de
morphe_server.c, permitindo comparação BIT A BIT com a FPGA.
"""
from __future__ import annotations

import math
import numpy as np

from morphe_protocol import (
    FIR_MODO_RET,
    FIR_MODO_HAMM,
    FIR_MODO_BLACK,
    FIR_MODO_HANN,
    FIR_MODO_OFF,
)

Q1516_ESCALA: int = 1 << 16          # 65536
Q1516_MIN: int    = -(1 << 31)       # -2147483648
Q1516_MAX: int    = (1 << 31) - 1    # +2147483647

# Número de taps fixo por janela (espelha fir_gerar_coeficientes em C).
FIR_TAPS_POR_MODO: dict[int, int] = {
    FIR_MODO_RET:   127,
    FIR_MODO_HAMM:  253,
    FIR_MODO_BLACK: 379,
    FIR_MODO_HANN:  253,
}


def _llround_array(x: np.ndarray) -> np.ndarray:
    """Arredonda metade para longe de zero, igual a llround() do C."""
    x = np.asarray(x, dtype=np.float64)
    return np.where(x >= 0.0, np.floor(x + 0.5), -np.floor(-x + 0.5))


def para_q1516(x: np.ndarray) -> np.ndarray:
    """Valores reais -> inteiros Q15.16 em int64 (arredondados e saturados em 32 bits)."""
    scaled = _llround_array(np.asarray(x, dtype=np.float64) * Q1516_ESCALA)
    return np.clip(scaled, Q1516_MIN, Q1516_MAX).astype(np.int64)


def de_q1516(q: np.ndarray) -> np.ndarray:
    """Inteiros Q15.16 -> valores reais float64."""
    return np.asarray(q, dtype=np.float64) / float(Q1516_ESCALA)


def gerar_coeficientes_fir(modo_efetivo: int, fc_hz: float, fs_hz: float
                           ) -> tuple[np.ndarray, np.ndarray]:
    """Gera os coeficientes passa-baixas por janelamento (h_float, h_q1516).

    Reproduz exatamente fir_gerar_coeficientes() de morphe_server.c:
      modo_efetivo: 1=Retangular(127), 2=Hamming(253), 3=Blackman(379), 4=Hanning(253)
    """
    if modo_efetivo not in FIR_TAPS_POR_MODO:
        raise ValueError(f"Modo sem coeficientes FIR: {modo_efetivo}")
    if fs_hz <= 0.0 or fc_hz <= 0.0 or fc_hz >= 0.5 * fs_hz:
        raise ValueError(f"Exige 0 < fc < fs/2 (fc={fc_hz}, fs={fs_hz})")

    N = FIR_TAPS_POR_MODO[modo_efetivo]
    tipo = modo_efetivo - 1  # 0=Ret, 1=Hamm, 2=Black, 3=Hann
    wc = 2.0 * math.pi * float(fc_hz) / float(fs_hz)
    alpha = (N - 1) / 2.0

    n = np.arange(N, dtype=np.float64)
    m = n - alpha
    hd = np.where(np.abs(m) < 1e-12, wc / math.pi,
                  np.sin(wc * m) / (math.pi * np.where(np.abs(m) < 1e-12, 1.0, m)))

    if tipo == 1:
        w = 0.54 - 0.46 * np.cos(2.0 * math.pi * n / (N - 1))
    elif tipo == 2:
        w = (0.42 - 0.50 * np.cos(2.0 * math.pi * n / (N - 1))
             + 0.08 * np.cos(4.0 * math.pi * n / (N - 1)))
    elif tipo == 3:
        w = 0.50 - 0.50 * np.cos(2.0 * math.pi * n / (N - 1))
    else:
        w = np.ones(N, dtype=np.float64)

    h = hd * w
    h_norm = h / float(np.sum(h))
    h_q = para_q1516(h_norm)
    return h_norm, h_q


def fir_referencia_q1516(x_q: np.ndarray, modo_efetivo: int,
                         fc_hz: float, fs_hz: float) -> np.ndarray:
    """Referência em ponto fixo do FIR.v no NumPy (igualdade BIT A BIT).

    Replica:
      y[n] = saturate_q1516( (sum_{k=0}^{N-1} h[k] * x[n - k]) >>> 16 )
    com x[m] = 0 para m < 0 e acumulador signed de 80 bits.
    """
    x_arr = np.asarray(x_q, dtype=np.int64).ravel()
    if modo_efetivo == FIR_MODO_OFF:
        return x_arr.copy()

    _, h_q = gerar_coeficientes_fir(modo_efetivo, fc_hz, fs_hz)
    n_samples = x_arr.size
    if n_samples == 0:
        return np.empty(0, dtype=np.int64)

    # Verifica se o acumulador cabe com folga em int64 (evita overflow silencioso
    # para entradas extremas próximas de ±32767 em Q15.16).
    max_x = int(np.max(np.abs(x_arr)))
    soma_abs_h = int(np.sum(np.abs(h_q)))
    if max_x * soma_abs_h < (1 << 62):
        acc = np.convolve(x_arr, h_q, mode="full")[:n_samples]
        shifted = acc >> 16
        return np.clip(shifted, Q1516_MIN, Q1516_MAX).astype(np.int64)

    # Fallback exato em precisão arbitrária (inteiros Python) para sinais extremos
    x_obj = x_arr.astype(object)
    h_obj = h_q.astype(object)
    acc_obj = np.convolve(x_obj, h_obj, mode="full")[:n_samples]
    out = np.empty(n_samples, dtype=np.int64)
    for i, val in enumerate(acc_obj):
        s = val >> 16
        if s > Q1516_MAX:
            s = Q1516_MAX
        elif s < Q1516_MIN:
            s = Q1516_MIN
        out[i] = s
    return out


def comparar_q1516(y_fpga_q: np.ndarray, y_ref_q: np.ndarray) -> dict:
    """Métricas de comparação bit-a-bit entre saída Q15.16 da FPGA e referência."""
    a = np.asarray(y_fpga_q, dtype=np.int64).ravel()
    b = np.asarray(y_ref_q, dtype=np.int64).ravel()
    n = min(a.size, b.size)
    a, b = a[:n], b[:n]
    diff_lsb = a - b
    iguais = int(np.sum(diff_lsb == 0))
    max_lsb = int(np.max(np.abs(diff_lsb))) if n > 0 else 0

    af = de_q1516(a)
    bf = de_q1516(b)
    err = af - bf
    rmse = float(np.sqrt(np.mean(err ** 2))) if n > 0 else 0.0
    p_sig = float(np.sum(bf ** 2))
    p_err = float(np.sum(err ** 2))
    if p_err == 0.0:
        snr_db = float("inf")
    elif p_sig == 0.0:
        snr_db = float("-inf")
    else:
        snr_db = 10.0 * math.log10(p_sig / p_err)

    return {
        "n": n,
        "iguais": iguais,
        "max_diff_lsb": max_lsb,
        "max_diff_float": max_lsb / float(Q1516_ESCALA),
        "rmse": rmse,
        "snr_db": snr_db,
    }


def espectro_unilateral(x: np.ndarray, fs: float) -> tuple[np.ndarray, np.ndarray]:
    """Calcula frequências [0..fs/2] e magnitude |X(f)|/N via rfft."""
    arr = np.asarray(x, dtype=np.float64).ravel()
    n = arr.size
    if n == 0:
        return np.empty(0), np.empty(0)
    fs_eff = float(fs) if fs > 0 else 1.0
    freqs = np.fft.rfftfreq(n, d=1.0 / fs_eff)
    mag = np.abs(np.fft.rfft(arr)) / float(n)
    return freqs, mag


def salvar_wav(path: str, x: np.ndarray, fs: float, formato: str = "float32") -> None:
    """Salva um vetor mono em arquivo .wav (float32 ou int16)."""
    from scipy.io import wavfile
    arr = np.clip(np.asarray(x, dtype=np.float64).ravel(), -1.0, 1.0)
    sr = max(1, int(round(fs)))
    if formato == "int16":
        dados = np.round(arr * 32767.0).astype(np.int16)
    else:
        dados = arr.astype(np.float32)
    wavfile.write(path, sr, dados)

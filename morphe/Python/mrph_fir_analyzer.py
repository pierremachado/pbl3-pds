"""mrph_fir_analyzer.py — lógica pura (sem Tkinter) de análise de bundles .mrph de FIR.

Separa completamente a validação de bundles de Filtro FIR da análise de FFT:
  - Valida bundles .mrph de FIR (seções x, y e opcionalmente y_ref)
  - Extrai metadados da janela, N_taps, fc e fs
  - Compara FPGA (Q15.16) × referência Q15.16 (igualdade bit a bit)
  - Compara FPGA (Q15.16) × referência em ponto flutuante float64 (tempo e frequência)
  - Analisa quantização de coeficientes/entrada/saída e tolerância teórica
  - Analisa overflow/saturação Q15.16 e folga do acumulador de 80 bits
  - Calcula resposta em frequência do filtro H_float(f) × H_q1516(f)
  - Formata relatórios (.txt/.md/.csv) e exporta gráficos em alta resolução (300 DPI)
  - Suporta comparação em lote de múltiplos bundles .mrph (ex.: 4 janelas)
"""
from __future__ import annotations

import csv
import datetime as _dt
import math
import os
import re
from typing import Optional

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

import dsp_core as dsp
import fir_core
from morphe_protocol import (
    FIR_MODO_BLACK,
    FIR_MODO_HAMM,
    FIR_MODO_HANN,
    FIR_MODO_OFF,
    FIR_MODO_RET,
)


Q1516_MIN_FLOAT = fir_core.Q1516_MIN / float(fir_core.Q1516_ESCALA)   # -32768.0
Q1516_MAX_FLOAT = fir_core.Q1516_MAX / float(fir_core.Q1516_ESCALA)   # +32767.99998474...
Q1516_LSB       = 1.0 / float(fir_core.Q1516_ESCALA)                  # 2^-16 ~= 1.5259e-5
Q1516_HALF_LSB  = 0.5 * Q1516_LSB                                     # 2^-17 ~= 7.6294e-6
ACC_BITS_HW     = 80
ACC_MAX_SIGNED  = (1 << (ACC_BITS_HW - 1)) - 1

MODO_NOMES_CURTOS: dict[int, str] = {
    FIR_MODO_RET:   "Retangular",
    FIR_MODO_HAMM:  "Hamming",
    FIR_MODO_BLACK: "Blackman",
    FIR_MODO_HANN:  "Hanning",
    FIR_MODO_OFF:   "Bypass (OFF)",
}


def validar_bundle_fir(bundle: dict) -> None:
    """Recusa, com mensagem clara, o que não é bundle de Filtro FIR."""
    title = bundle.get("title", "").lower()
    names = {s["name"] for s in bundle["sections"]}
    if names >= {"x", "X"} and "y" not in names:
        raise ValueError(
            "Este é um bundle de FFT (seções x e X). "
            "Abra-o na janela 'Comparar FFT (.mrph)' do Morphe."
        )
    if "fft" in title and names >= {"x", "y_raw", "y"}:
        raise ValueError(
            "Este é um dump de depuração da FFT do servidor (seções x, y_raw, y), "
            "não um bundle de Filtro FIR."
        )
    if names >= {"x", "y"}:
        return
    raise ValueError(
        f"Este bundle não é de Filtro FIR. title={bundle.get('title')!r}, "
        f"sections={sorted(names)}. Esperado: pelo menos as seções x e y "
        "(salvas pela janela do Filtro FIR)."
    )


def _detectar_modo_texto(texto: str) -> Optional[int]:
    t = texto.lower()
    if "retang" in t:
        return FIR_MODO_RET
    if "hamm" in t:
        return FIR_MODO_HAMM
    if "black" in t:
        return FIR_MODO_BLACK
    if "hann" in t:
        return FIR_MODO_HANN
    if "bypass" in t or "desligado" in t or " off" in t:
        return FIR_MODO_OFF
    return None


def _detectar_fc_texto(texto: str) -> Optional[float]:
    m = re.search(r"fc\s*=\s*([0-9]+(?:[.,][0-9]+)?)\s*hz", texto, flags=re.IGNORECASE)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", "."))
    except ValueError:
        return None


def extrair_parametros_fir(bundle: dict, path: Optional[str] = None) -> dict:
    """Extrai janela/modo, fc, fs e N_taps dos metadados de um bundle FIR."""
    validar_bundle_fir(bundle)
    x_sec = dsp.section_by_name(bundle, "x")
    y_sec = dsp.section_by_name(bundle, "y")
    y_ref_sec = None
    for sec in bundle["sections"]:
        if sec["name"] == "y_ref":
            y_ref_sec = sec
            break

    textos = [
        y_sec.get("description", ""),
        y_ref_sec.get("description", "") if y_ref_sec else "",
        bundle.get("title", ""),
        os.path.basename(path) if path else "",
    ]

    modo: Optional[int] = None
    for txt in textos:
        modo = _detectar_modo_texto(txt)
        if modo is not None:
            break

    fc_hz: Optional[float] = None
    for txt in textos:
        fc_hz = _detectar_fc_texto(txt)
        if fc_hz is not None:
            break
    if fc_hz is None and path:
        m = re.search(r"_(\d{2,6})(?:hz)?\.mrph$", os.path.basename(path), flags=re.IGNORECASE)
        if m:
            fc_hz = float(m.group(1))

    fs_hz = float(y_sec.get("fs") or x_sec.get("fs") or 1.0)
    n_taps = fir_core.FIR_TAPS_POR_MODO.get(modo, 0) if modo is not None else 0
    atraso_am = (n_taps - 1) / 2.0 if n_taps > 0 else 0.0
    atraso_ms = (1000.0 * atraso_am / fs_hz) if fs_hz > 0 else 0.0

    return {
        "modo": modo,
        "nome_janela": MODO_NOMES_CURTOS.get(modo, "Desconhecida") if modo is not None else "Desconhecida",
        "n_taps": n_taps,
        "fc_hz": fc_hz,
        "fs_hz": fs_hz,
        "atraso_grupo_amostras": atraso_am,
        "atraso_grupo_ms": atraso_ms,
        "tem_y_ref_no_bundle": y_ref_sec is not None,
    }


def _escolher_janela_zoom(y: np.ndarray, n_taps: int, largura: int = 2000) -> tuple[int, int]:
    """Escolhe um trecho interno representativo (longe de picos de borda) para zoom."""
    n = y.size
    if n <= largura:
        return 0, n

    margem = min(max(n_taps * 2, 1024), n // 6)
    ini_busca = margem
    fim_busca = n - margem
    if fim_busca - ini_busca <= largura:
        return ini_busca, min(n, ini_busca + largura)

    # Encontra o bloco de maior energia RMS no interior do sinal (trecho de voz/sinal útil)
    passo = max(1, largura // 4)
    melhor_e = -1.0
    melhor_i = ini_busca
    for i in range(ini_busca, fim_busca - largura + 1, passo):
        seg = y[i:i + largura]
        e = float(np.mean(seg * seg))
        if e > melhor_e:
            melhor_e = e
            melhor_i = i
    return melhor_i, melhor_i + largura


def _espectro_para_dbfs(mag_unilateral: np.ndarray, n_samples: int,
                        eps: float = 1e-12) -> np.ndarray:
    """Converte |rfft(x)|/N para dBFS unilateral (FS = 1,0 -> senoide de pico 1 = 0 dBFS)."""
    amp = np.asarray(mag_unilateral, dtype=np.float64).copy()
    if amp.size > 2:
        if n_samples % 2 == 0:
            amp[1:-1] *= 2.0
        else:
            amp[1:] *= 2.0
    elif amp.size == 2 and n_samples % 2 == 1:
        amp[1] *= 2.0
    return 20.0 * np.log10(amp + eps)


def _analisar_resposta_filtro(h_float: np.ndarray, h_q: np.ndarray,
                              fc_hz: float, fs_hz: float,
                              n_fft_h: int = 16384) -> dict:
    """Calcula resposta em frequência H_float(f) vs H_q1516(f) e especificações espectrais."""
    h_q_f = fir_core.de_q1516(h_q)
    freqs_h = np.fft.rfftfreq(n_fft_h, d=1.0 / fs_hz)
    H_flt = np.fft.rfft(h_float, n=n_fft_h)
    H_q = np.fft.rfft(h_q_f, n=n_fft_h)

    eps = 1e-12
    mag_flt = np.abs(H_flt)
    mag_q = np.abs(H_q)
    mag_flt_db = 20.0 * np.log10(mag_flt + eps)
    mag_q_db = 20.0 * np.log10(mag_q + eps)
    diff_mag = np.abs(mag_q - mag_flt)

    # Banda de passagem e banda de rejeição conforme especificação de projeto
    # (para fc = 3350 Hz: PB <= 3000 Hz, transição 3000..3700 Hz, SB >= 3700 Hz)
    meia_transicao_hz = 350.0
    fp_lim = max(0.0, fc_hz - meia_transicao_hz)
    fs_lim = min(0.49 * fs_hz, fc_hz + meia_transicao_hz)

    pb_mask = freqs_h <= fp_lim
    sb_mask = freqs_h >= fs_lim

    pb_ripple_flt_db = float(np.max(mag_flt_db[pb_mask]) - np.min(mag_flt_db[pb_mask])) if np.any(pb_mask) else float("nan")
    pb_ripple_q_db = float(np.max(mag_q_db[pb_mask]) - np.min(mag_q_db[pb_mask])) if np.any(pb_mask) else float("nan")
    sb_atten_flt_db = float(-np.max(mag_flt_db[sb_mask])) if np.any(sb_mask) else float("nan")
    sb_atten_q_db = float(-np.max(mag_q_db[sb_mask])) if np.any(sb_mask) else float("nan")

    # Fase desenrolada na banda passante
    fase_flt = np.unwrap(np.angle(H_flt))
    fase_q = np.unwrap(np.angle(H_q))

    return {
        "freqs": freqs_h,
        "mag_float": mag_flt,
        "mag_q1516": mag_q,
        "mag_float_db": mag_flt_db,
        "mag_q1516_db": mag_q_db,
        "diff_mag": diff_mag,
        "max_diff_mag": float(np.max(diff_mag)),
        "rms_diff_mag": float(np.sqrt(np.mean(diff_mag ** 2))),
        "pb_lim_hz": fp_lim,
        "sb_lim_hz": fs_lim,
        "pb_ripple_float_db": pb_ripple_flt_db,
        "pb_ripple_q1516_db": pb_ripple_q_db,
        "sb_atten_float_db": sb_atten_flt_db,
        "sb_atten_q1516_db": sb_atten_q_db,
        "fase_float": fase_flt,
        "fase_q1516": fase_q,
    }


def analisar_bundle_fir(bundle: dict,
                        path: Optional[str] = None,
                        modo_override: Optional[int] = None,
                        fc_override: Optional[float] = None) -> dict:
    """Executa análise completa de um bundle .mrph de Filtro FIR.

    Compara y_fpga contra:
      1. Referência ponto fixo Q15.16 (igualdade bit a bit)
      2. Referência ponto flutuante float64 (tempo, frequência, quantização e overflow)
    """
    params = extrair_parametros_fir(bundle, path=path)
    if modo_override is not None:
        params["modo"] = int(modo_override)
        params["nome_janela"] = MODO_NOMES_CURTOS.get(params["modo"], "Desconhecida")
        params["n_taps"] = fir_core.FIR_TAPS_POR_MODO.get(params["modo"], 0)
    if fc_override is not None:
        params["fc_hz"] = float(fc_override)

    modo = params["modo"]
    fc_hz = params["fc_hz"]
    fs_hz = params["fs_hz"]
    if modo is None:
        raise ValueError(
            "Não foi possível detectar o tipo de janela no bundle .mrph. "
            "Informe a janela manualmente."
        )
    if modo != FIR_MODO_OFF and (fc_hz is None or fc_hz <= 0.0 or fc_hz >= 0.5 * fs_hz):
        raise ValueError(
            f"Frequência de corte inválida ou ausente no bundle (fc={fc_hz}, fs={fs_hz})."
        )

    n_taps = fir_core.FIR_TAPS_POR_MODO.get(modo, 0)
    params["n_taps"] = n_taps
    params["atraso_grupo_amostras"] = (n_taps - 1) / 2.0 if n_taps > 0 else 0.0
    params["atraso_grupo_ms"] = (1000.0 * params["atraso_grupo_amostras"] / fs_hz) if fs_hz > 0 else 0.0

    x_sec = dsp.section_by_name(bundle, "x")
    y_sec = dsp.section_by_name(bundle, "y")

    n_arr = x_sec["n"]
    x = np.asarray(x_sec["data"], dtype=np.float64)
    y_fpga = np.asarray(y_sec["data"], dtype=np.float64)
    n_samples = min(x.size, y_fpga.size)
    n_arr = n_arr[:n_samples]
    x = x[:n_samples]
    y_fpga = y_fpga[:n_samples]

    # Quantizacao de x e y_fpga para inteiros Q15.16
    x_q = fir_core.para_q1516(x)
    y_fpga_q = fir_core.para_q1516(y_fpga)

    # Referência Q15.16 (bit-a-bit idêntica ao FIR.v)
    # Se o bundle já traz a seção y_ref (calculada sobre o x_q exato antes da
    # serialização float32) e não houve override manual, usa y_ref do bundle
    # para evitar 1 LSB de artefato de re-quantização de x em amplitudes altas.
    y_ref_sec = None
    for sec in bundle["sections"]:
        if sec["name"] == "y_ref":
            y_ref_sec = sec
            break

    if modo == FIR_MODO_OFF:
        h_float = np.array([1.0], dtype=np.float64)
        h_q = fir_core.para_q1516(h_float)
        y_ref_q = fir_core.para_q1516(y_ref_sec["data"][:n_samples]) if (
            y_ref_sec is not None and modo_override is None and fc_override is None
        ) else x_q.copy()
        y_ref_float = x.copy()
    else:
        h_float, h_q = fir_core.gerar_coeficientes_fir(modo, fc_hz, fs_hz)
        if y_ref_sec is not None and modo_override is None and fc_override is None:
            y_ref_q = fir_core.para_q1516(np.asarray(y_ref_sec["data"], dtype=np.float64)[:n_samples])
        else:
            y_ref_q = fir_core.fir_referencia_q1516(x_q, modo, fc_hz, fs_hz)
        y_ref_float = np.convolve(x, h_float, mode="full")[:n_samples]

    y_ref_q_float = fir_core.de_q1516(y_ref_q)

    # 1. Comparação bit-a-bit (FPGA Q15.16 × NumPy Q15.16)
    metricas_q1516 = fir_core.comparar_q1516(y_fpga_q, y_ref_q)

    # 2. Comparação ponto fixo × ponto flutuante (Domínio do Tempo)
    metricas_tempo_float = dsp.compute_error_metrics(y_fpga, y_ref_float)
    erro_tempo_float = y_fpga - y_ref_float
    erro_tempo_lsb = y_fpga_q - y_ref_q

    # Métricas no regime interno (excluindo bordas transitórias)
    margem_borda = min(max(n_taps, 64), n_samples // 4)
    if n_samples > 2 * margem_borda:
        sl = slice(margem_borda, n_samples - margem_borda)
        metricas_tempo_interno = dsp.compute_error_metrics(y_fpga[sl], y_ref_float[sl])
    else:
        metricas_tempo_interno = metricas_tempo_float

    # 3. Análise de quantização e tolerância teórica
    h_q_float = fir_core.de_q1516(h_q)
    err_h = h_q_float - h_float
    max_err_h = float(np.max(np.abs(err_h)))
    rms_err_h = float(np.sqrt(np.mean(err_h ** 2)))

    x_q_float = fir_core.de_q1516(x_q)
    err_x = x_q_float - x
    max_err_x = float(np.max(np.abs(err_x)))

    # Cota superior determinística do erro |y_fpga - y_float|:
    #   |sum(h_q*x_q) - sum(h_f*x)| + truncamento (>>> 16)
    # <= max|x| * sum|h_q - h_f| + sum|h_q| * max|x_q - x| + 1 LSB (truncamento)
    cota_erro_y = (
        float(np.max(np.abs(x))) * float(np.sum(np.abs(err_h)))
        + float(np.sum(np.abs(h_q_float))) * max_err_x
        + Q1516_LSB
    )
    quantizacao = {
        "lsb": Q1516_LSB,
        "half_lsb": Q1516_HALF_LSB,
        "max_err_h": max_err_h,
        "rms_err_h": rms_err_h,
        "h_dentro_meio_lsb": bool(max_err_h <= Q1516_HALF_LSB * 1.001),
        "max_err_x": max_err_x,
        "cota_teorica_erro_y": cota_erro_y,
        "y_dentro_tolerancia": bool(metricas_tempo_float["max_abs_error"] <= cota_erro_y * 1.001),
        "err_h": err_h,
    }

    # 4. Análise de overflow e saturação
    max_abs_x = float(np.max(np.abs(x))) if n_samples else 0.0
    max_abs_y = float(np.max(np.abs(y_fpga))) if n_samples else 0.0
    x_sat_q15 = int(np.sum((x > Q1516_MAX_FLOAT) | (x < Q1516_MIN_FLOAT)))
    y_sat_q15 = int(np.sum((y_fpga_q >= fir_core.Q1516_MAX) | (y_fpga_q <= fir_core.Q1516_MIN)))
    amostras_wav_clip = int(np.sum(np.abs(y_fpga) > 1.0))

    max_abs_xq = int(np.max(np.abs(x_q))) if n_samples else 0
    soma_abs_hq = int(np.sum(np.abs(h_q)))
    acc_pior_caso = max_abs_xq * soma_abs_hq
    acc_bits_usados = int(math.ceil(math.log2(acc_pior_caso + 1))) if acc_pior_caso > 0 else 0
    overflow = {
        "x_min": float(np.min(x)) if n_samples else 0.0,
        "x_max": float(np.max(x)) if n_samples else 0.0,
        "y_min": float(np.min(y_fpga)) if n_samples else 0.0,
        "y_max": float(np.max(y_fpga)) if n_samples else 0.0,
        "q1516_min": Q1516_MIN_FLOAT,
        "q1516_max": Q1516_MAX_FLOAT,
        "x_saturadas_q1516": x_sat_q15,
        "y_saturadas_q1516": y_sat_q15,
        "acc_pior_caso": acc_pior_caso,
        "acc_bits_hw": ACC_BITS_HW,
        "acc_bits_usados": acc_bits_usados,
        "acc_folga_bits": max(0, (ACC_BITS_HW - 1) - acc_bits_usados),
        "acc_overflow": bool(acc_pior_caso > ACC_MAX_SIGNED),
        "amostras_acima_1_wav": amostras_wav_clip,
        "pct_acima_1_wav": (100.0 * amostras_wav_clip / n_samples) if n_samples else 0.0,
        "margem_dinamica_x_pct": (100.0 * max_abs_x / 32768.0),
        "margem_dinamica_y_pct": (100.0 * max_abs_y / 32768.0),
    }

    # 5. Análise no domínio da frequência (|X(f)|, |Y_fpga(f)|, |Y_float(f)| em dBFS, FS=1.0)
    freqs, X_mag = fir_core.espectro_unilateral(x, fs_hz)
    _, Y_fpga_mag = fir_core.espectro_unilateral(y_fpga, fs_hz)
    _, Y_float_mag = fir_core.espectro_unilateral(y_ref_float, fs_hz)
    X_dbfs = _espectro_para_dbfs(X_mag, n_samples)
    Y_fpga_dbfs = _espectro_para_dbfs(Y_fpga_mag, n_samples)
    Y_float_dbfs = _espectro_para_dbfs(Y_float_mag, n_samples)
    spec_err = Y_fpga_mag - Y_float_mag
    metricas_freq = dsp.compute_error_metrics(Y_fpga_mag, Y_float_mag)

    # Atenuação da banda de rejeição em relação à banda passante (diferença de picos em dBFS)
    # Usa a banda de transição especificada no projeto (±350 Hz em torno de fc -> PB <= 3 kHz, SB >= 3,7 kHz)
    if modo != FIR_MODO_OFF and fc_hz is not None:
        f_pb_sinal = min(3000.0, max(0.0, fc_hz - 350.0))
        f_sb_sinal = min(0.45 * fs_hz, fc_hz + 350.0)
        pb_mask = freqs <= f_pb_sinal
        sb_mask = freqs >= f_sb_sinal
        pb_peak_fpga_dbfs = float(np.max(Y_fpga_dbfs[pb_mask])) if np.any(pb_mask) else float("nan")
        sb_peak_fpga_dbfs = float(np.max(Y_fpga_dbfs[sb_mask])) if np.any(sb_mask) else float("nan")
        pb_peak_float_dbfs = float(np.max(Y_float_dbfs[pb_mask])) if np.any(pb_mask) else float("nan")
        sb_peak_float_dbfs = float(np.max(Y_float_dbfs[sb_mask])) if np.any(sb_mask) else float("nan")
        atten_sb_fpga_db = (
            pb_peak_fpga_dbfs - sb_peak_fpga_dbfs
            if (not np.isnan(pb_peak_fpga_dbfs) and not np.isnan(sb_peak_fpga_dbfs))
            else float("nan")
        )
        atten_sb_float_db = (
            pb_peak_float_dbfs - sb_peak_float_dbfs
            if (not np.isnan(pb_peak_float_dbfs) and not np.isnan(sb_peak_float_dbfs))
            else float("nan")
        )
    else:
        f_pb_sinal = 0.0
        f_sb_sinal = 0.0
        pb_peak_fpga_dbfs = float("nan")
        sb_peak_fpga_dbfs = float("nan")
        pb_peak_float_dbfs = float("nan")
        sb_peak_float_dbfs = float("nan")
        atten_sb_fpga_db = 0.0
        atten_sb_float_db = 0.0

    espectro = {
        "freqs": freqs,
        "X_mag": X_mag,
        "Y_fpga_mag": Y_fpga_mag,
        "Y_float_mag": Y_float_mag,
        "X_dbfs": X_dbfs,
        "Y_fpga_dbfs": Y_fpga_dbfs,
        "Y_float_dbfs": Y_float_dbfs,
        "erro_mag": spec_err,
        "metricas": metricas_freq,
        "f_passband_hz": f_pb_sinal,
        "f_stopband_hz": f_sb_sinal,
        "pb_peak_fpga_dbfs": pb_peak_fpga_dbfs,
        "sb_peak_fpga_dbfs": sb_peak_fpga_dbfs,
        "pb_peak_float_dbfs": pb_peak_float_dbfs,
        "sb_peak_float_dbfs": sb_peak_float_dbfs,
        "atenuacao_stopband_fpga_db": atten_sb_fpga_db,
        "atenuacao_stopband_float_db": atten_sb_float_db,
    }

    # 6. Resposta em frequência teórica vs quantizada do filtro H(f)
    if modo != FIR_MODO_OFF and fc_hz is not None:
        resposta_h = _analisar_resposta_filtro(h_float, h_q, fc_hz, fs_hz)
    else:
        resposta_h = None

    zoom_ini, zoom_fim = _escolher_janela_zoom(y_fpga, n_taps)

    return {
        "params": params,
        "n": n_arr,
        "x": x,
        "y_fpga": y_fpga,
        "y_ref_q1516": y_ref_q_float,
        "y_ref_float": y_ref_float,
        "erro_tempo_float": erro_tempo_float,
        "erro_tempo_lsb": erro_tempo_lsb,
        "h_float": h_float,
        "h_q1516": h_q_float,
        "h_q1516_int": h_q,
        "metricas_q1516": metricas_q1516,
        "metricas_tempo_float": metricas_tempo_float,
        "metricas_tempo_interno": metricas_tempo_interno,
        "quantizacao": quantizacao,
        "overflow": overflow,
        "espectro": espectro,
        "resposta_h": resposta_h,
        "zoom": (zoom_ini, zoom_fim),
    }


def _fmt_snr(snr: float) -> str:
    if snr == float("inf"):
        return "infinito (exato)"
    if snr == float("-inf"):
        return "-inf (referencia ~0)"
    if np.isnan(snr):
        return "n/a"
    return f"{snr:.2f} dB"


def formatar_relatorio_fir(res: dict, bundle: dict,
                           path: Optional[str] = None) -> str:
    """Formata relatório textual completo de validação do Filtro FIR."""
    p = res["params"]
    mq = res["metricas_q1516"]
    mt = res["metricas_tempo_float"]
    mi = res["metricas_tempo_interno"]
    q = res["quantizacao"]
    ov = res["overflow"]
    esp = res["espectro"]
    mf = esp["metricas"]
    rh = res["resposta_h"]
    x_sec = dsp.section_by_name(bundle, "x")

    ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# RELATORIO DE VALIDACAO NUMERICA — FILTRO FIR MORPHE (FPGA vs SOFTWARE)",
        f"# gerado:        {ts}",
        f"# bundle:        {path or '-'}",
        f"# bundle_saved:  {bundle.get('saved', '-')}",
        f"# sinal_entrada: {x_sec.get('description', '-')}",
        "",
        "## 1. PARAMETROS DO FILTRO",
        f"janela:                  {p['nome_janela']}",
        f"n_taps (N):              {p['n_taps']}",
        f"fc_hz:                   {p['fc_hz']} Hz",
        f"fs_hz:                   {p['fs_hz']} Hz",
        f"n_amostras:              {len(res['x'])}",
        f"atraso_de_grupo:         {p['atraso_grupo_amostras']:.1f} amostras ({p['atraso_grupo_ms']:.3f} ms)",
        "",
        "## 2. VERIFICACAO BIT-A-BIT (FPGA Q15.16 vs REFERENCIA NUMPY Q15.16)",
        f"amostras_identicas:      {mq['iguais']} / {mq['n']} ({100.0 * mq['iguais'] / max(mq['n'], 1):.4f}%)",
        f"erro_max_lsb:            {mq['max_diff_lsb']} LSB ({mq['max_diff_float']:.6e})",
        f"rmse:                    {mq['rmse']:.6e}",
        f"snr_db:                  {_fmt_snr(mq['snr_db'])}",
        "",
        "## 3. VERIFICACAO NO DOMINIO DO TEMPO (FPGA Q15.16 vs REFERENCIA FLOAT64)",
        f"erro_abs_max_global:     {mt['max_abs_error']:.6e}",
        f"erro_rms_global:         {mt['rms_error']:.6e}",
        f"sqnr_global_db:          {_fmt_snr(mt['snr_db'])}",
        f"erro_abs_max_interno:    {mi['max_abs_error']:.6e}  (sem bordas transitorias)",
        f"erro_rms_interno:        {mi['rms_error']:.6e}",
        f"sqnr_interno_db:         {_fmt_snr(mi['snr_db'])}",
        "",
        "## 4. ANALISE DE QUANTIZACAO Q15.16 (32 BITS COM SINAL)",
        f"resolucao_1_lsb:         {q['lsb']:.6e} (2^-16)",
        f"limite_arredond_h:       {q['half_lsb']:.6e} (0.5 LSB = 2^-17)",
        f"erro_max_coef_h:         {q['max_err_h']:.6e}  [OK <= 0.5 LSB: {q['h_dentro_meio_lsb']}]",
        f"erro_rms_coef_h:         {q['rms_err_h']:.6e}",
        f"erro_max_entrada_x:      {q['max_err_x']:.6e}",
        f"cota_teorica_erro_y:     {q['cota_teorica_erro_y']:.6e}",
        f"dentro_tolerancia:       {q['y_dentro_tolerancia']}",
        "",
        "## 5. ANALISE DE OVERFLOW E SATURACAO",
        f"faixa_q1516:             [{ov['q1516_min']:.1f}, {ov['q1516_max']:.6f}]",
        f"faixa_entrada_x:         [{ov['x_min']:.6f}, {ov['x_max']:.6f}] ({ov['margem_dinamica_x_pct']:.3f}% da escala)",
        f"faixa_saida_y_fpga:      [{ov['y_min']:.6f}, {ov['y_max']:.6f}] ({ov['margem_dinamica_y_pct']:.3f}% da escala)",
        f"saturacoes_entrada_q15:  {ov['x_saturadas_q1516']}",
        f"saturacoes_saida_q15:    {ov['y_saturadas_q1516']}",
        f"acumulador_hw_bits:      {ov['acc_bits_hw']} bits signed (pior caso usa {ov['acc_bits_usados']} bits; folga = {ov['acc_folga_bits']} bits)",
        f"overflow_acumulador:     {ov['acc_overflow']}",
        f"amostras_|y|>1 (WAV):    {ov['amostras_acima_1_wav']} ({ov['pct_acima_1_wav']:.4f}% — clipping apenas na gravacao .wav, nao na FPGA)",
        "",
        "## 6. VERIFICACAO NO DOMINIO DA FREQUENCIA (|Y_fpga(f)| vs |Y_float(f)|)",
        f"erro_espectral_max:      {mf['max_abs_error']:.6e}",
        f"erro_espectral_rms:      {mf['rms_error']:.6e}",
        f"snr_espectral_db:        {_fmt_snr(mf['snr_db'])}",
        f"pico_passband_fpga:      {esp['pb_peak_fpga_dbfs']:.2f} dBFS (f <= {esp['f_passband_hz']:.0f} Hz)",
        f"pico_stopband_fpga:      {esp['sb_peak_fpga_dbfs']:.2f} dBFS (f >= {esp['f_stopband_hz']:.0f} Hz)",
        f"atenuacao_ruido_fpga:    {esp['atenuacao_stopband_fpga_db']:.2f} dB (SB >= {esp['f_stopband_hz']:.0f} Hz vs PB <= {esp['f_passband_hz']:.0f} Hz)",
        f"atenuacao_ruido_float:   {esp['atenuacao_stopband_float_db']:.2f} dB (SB >= {esp['f_stopband_hz']:.0f} Hz vs PB <= {esp['f_passband_hz']:.0f} Hz)",
    ]

    if rh is not None:
        lines.extend([
            "",
            "## 7. RESPOSTA EM FREQUENCIA DO FILTRO H(f) (FLOAT64 vs Q15.16)",
            f"erro_max_|Hq - Hflt|:    {rh['max_diff_mag']:.6e}",
            f"erro_rms_|Hq - Hflt|:    {rh['rms_diff_mag']:.6e}",
            f"ripple_passband_float:   {rh['pb_ripple_float_db']:.4f} dB (f <= {rh['pb_lim_hz']:.0f} Hz)",
            f"ripple_passband_q1516:   {rh['pb_ripple_q1516_db']:.4f} dB",
            f"atten_stopband_float:    {rh['sb_atten_float_db']:.2f} dB (f >= {rh['sb_lim_hz']:.0f} Hz)",
            f"atten_stopband_q1516:    {rh['sb_atten_q1516_db']:.2f} dB",
        ])

    return "\n".join(lines) + "\n"


def _estilizar_eixo(ax) -> None:
    ax.grid(True, linestyle="--", alpha=0.35, linewidth=0.7)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def _salvar_fig(fig: Figure, path: str, dpi: int = 300) -> str:
    FigureCanvasAgg(fig)
    fig.tight_layout()
    fig.savefig(path, dpi=dpi, bbox_inches="tight")
    return path


def exportar_graficos_fir(res: dict, pasta_saida: str,
                          prefixo: Optional[str] = None,
                          dpi: int = 300) -> list[str]:
    """Exporta 4 figuras prontas para apresentação (300 DPI) de um bundle FIR."""
    os.makedirs(pasta_saida, exist_ok=True)
    p = res["params"]
    if not prefixo:
        slug = re.sub(r"[^a-z0-9]+", "_", p["nome_janela"].lower()).strip("_")
        fc_tag = int(round(p["fc_hz"])) if p["fc_hz"] else 0
        prefixo = f"{slug}_{fc_tag}Hz"

    salvos: list[str] = []
    fs = p["fs_hz"]
    titulo_base = f"FIR {p['nome_janela']} (N={p['n_taps']}, fc={p['fc_hz']:g} Hz, fs={fs:g} Hz)"

    # --- 1. Domínio do tempo (zoom no trecho útil) + erro FPGA vs float64 ---
    zi, zf = res["zoom"]
    n_z = res["n"][zi:zf]
    t_ms = 1000.0 * n_z / fs if fs > 1.0 else n_z.astype(np.float64)
    xlabel_t = "Tempo (ms)" if fs > 1.0 else "Amostra n"

    fig1 = Figure(figsize=(10, 7.5), dpi=dpi)
    ax1, ax2, ax3 = fig1.subplots(3, 1, sharex=True)
    ax1.plot(t_ms, res["x"][zi:zf], color=dsp.COLOR_X, linewidth=0.9, label="Entrada x[n]")
    ax1.set_title(f"{titulo_base} — Domínio do Tempo (zoom amostras {zi}..{zf})")
    ax1.set_ylabel("x[n]")
    ax1.legend(loc="upper right", fontsize=8)
    _estilizar_eixo(ax1)

    ax2.plot(t_ms, res["y_fpga"][zi:zf], color=dsp.COLOR_Y, linewidth=1.1, label="FPGA (Q15.16)")
    ax2.plot(t_ms, res["y_ref_float"][zi:zf], color="#dc2626", linewidth=0.9, linestyle="--", label="Referência float64")
    ax2.set_ylabel("y[n]")
    ax2.legend(loc="upper right", fontsize=8)
    _estilizar_eixo(ax2)

    err_z = res["erro_tempo_float"][zi:zf]
    ax3.plot(t_ms, err_z, color="#ea580c", linewidth=0.8)
    ax3.set_xlabel(xlabel_t)
    ax3.set_ylabel("Erro (FPGA − float64)")
    ax3.set_title(
        f"Erro de quantização no trecho | RMSE = {res['metricas_tempo_interno']['rms_error']:.3e} | "
        f"SQNR = {_fmt_snr(res['metricas_tempo_interno']['snr_db'])}",
        fontsize=9,
    )
    _estilizar_eixo(ax3)
    salvos.append(_salvar_fig(fig1, os.path.join(pasta_saida, f"{prefixo}_01_tempo_erro.png"), dpi))

    # --- 2. Domínio da frequência: |X|, |Y_fpga|, |Y_float| em dBFS e erro espectral ---
    esp = res["espectro"]
    freqs = esp["freqs"]
    X_db = esp["X_dbfs"]
    Yf_db = esp["Y_fpga_dbfs"]
    Yr_db = esp["Y_float_dbfs"]

    fig2 = Figure(figsize=(10, 7.5), dpi=dpi)
    ax1, ax2, ax3 = fig2.subplots(3, 1, sharex=True)
    ax1.plot(freqs, X_db, color=dsp.COLOR_X, alpha=0.55, linewidth=0.7, label="|X(f)| Entrada")
    ax1.plot(freqs, Yf_db, color=dsp.COLOR_Y, alpha=0.9, linewidth=0.8, label="|Y_fpga(f)| Saída")
    if p["fc_hz"]:
        ax1.axvline(p["fc_hz"], color="#dc2626", linestyle="--", linewidth=0.9, label=f"fc = {p['fc_hz']:g} Hz")
    rh = res["resposta_h"]
    if rh is not None:
        titulo_esp = (
            f"{titulo_base} — Domínio da Frequência "
            f"(atenuação |H| ≥ {rh['sb_lim_hz']:.0f} Hz: {rh['sb_atten_q1516_db']:.2f} dB)"
        )
    else:
        titulo_esp = f"{titulo_base} — Domínio da Frequência"
    ax1.set_title(titulo_esp)
    ax1.set_ylabel("Magnitude (dBFS)")
    ax1.legend(loc="upper right", fontsize=8)
    _estilizar_eixo(ax1)

    ax2.plot(freqs, Yf_db, color=dsp.COLOR_Y, linewidth=0.9, label="|Y_fpga(f)| Q15.16")
    ax2.plot(freqs, Yr_db, color="#dc2626", linewidth=0.8, linestyle="--", alpha=0.85, label="|Y_float(f)| float64")
    ax2.set_ylabel("Magnitude (dBFS)")
    ax2.legend(loc="upper right", fontsize=8)
    _estilizar_eixo(ax2)

    ax3.plot(freqs, np.abs(esp["erro_mag"]), color="#ea580c", linewidth=0.8)
    ax3.set_xlabel("Frequência (Hz)")
    ax3.set_ylabel("||Y_fpga| − |Y_float||")
    ax3.set_title(
        f"Erro espectral absoluto | máx = {esp['metricas']['max_abs_error']:.3e} | "
        f"SNR espectral = {_fmt_snr(esp['metricas']['snr_db'])}",
        fontsize=9,
    )
    _estilizar_eixo(ax3)
    salvos.append(_salvar_fig(fig2, os.path.join(pasta_saida, f"{prefixo}_02_espectro_comparacao.png"), dpi))

    # --- 3. Resposta do filtro H(f) e h[n] ---
    if res["resposta_h"] is not None:
        rh = res["resposta_h"]
        fig3 = Figure(figsize=(10, 7.5), dpi=dpi)
        ax1, ax2, ax3 = fig3.subplots(3, 1)

        k_idx = np.arange(len(res["h_float"]))
        ax1.plot(k_idx, res["h_float"], color="#dc2626", linewidth=1.1, label="h[k] float64")
        ax1.plot(k_idx, res["h_q1516"], color=dsp.COLOR_Y, linewidth=0.9, linestyle="--", label="h[k] Q15.16")
        ax1.set_title(f"{titulo_base} — Resposta ao Impulso h[k] e Resposta em Frequência |H(f)|")
        ax1.set_xlabel("Índice k (taps)")
        ax1.set_ylabel("h[k]")
        ax1.legend(loc="upper right", fontsize=8)
        _estilizar_eixo(ax1)

        ax2.plot(rh["freqs"], rh["mag_float_db"], color="#dc2626", linewidth=1.1, label="|H_float(f)| (dB)")
        ax2.plot(rh["freqs"], rh["mag_q1516_db"], color=dsp.COLOR_Y, linewidth=0.9, linestyle="--", label="|H_q15.16(f)| (dB)")
        if p["fc_hz"]:
            ax2.axvline(p["fc_hz"], color="#2563eb", linestyle=":", linewidth=1.0, label=f"fc = {p['fc_hz']:g} Hz")
        ax2.set_ylim(-120, 5)
        ax2.set_xlabel("Frequência (Hz)")
        ax2.set_ylabel("Magnitude (dB)")
        ax2.legend(loc="upper right", fontsize=8)
        _estilizar_eixo(ax2)

        ax3.plot(rh["freqs"], rh["diff_mag"], color="#ea580c", linewidth=0.9)
        ax3.set_xlabel("Frequência (Hz)")
        ax3.set_ylabel("||H_q15.16| − |H_float||")
        ax3.set_title(
            f"Erro de quantização em |H(f)| | máx = {rh['max_diff_mag']:.3e} | "
            f"stopband Q15.16 = {rh['sb_atten_q1516_db']:.2f} dB",
            fontsize=9,
        )
        _estilizar_eixo(ax3)
        salvos.append(_salvar_fig(fig3, os.path.join(pasta_saida, f"{prefixo}_03_resposta_filtro_H.png"), dpi))

    # --- 4. Quantização: histograma do erro na saída + erro dos coeficientes ---
    fig4 = Figure(figsize=(10, 5.2), dpi=dpi)
    ax1, ax2 = fig4.subplots(1, 2)
    margem = min(max(p["n_taps"], 64), len(res["erro_tempo_float"]) // 4)
    err_int = res["erro_tempo_float"][margem:len(res["erro_tempo_float"]) - margem] \
        if len(res["erro_tempo_float"]) > 2 * margem else res["erro_tempo_float"]

    err_int_lsb = err_int / Q1516_LSB
    mean_lsb = float(np.mean(err_int_lsb))
    rmse_lsb = float(np.sqrt(np.mean(err_int_lsb ** 2)))
    ax1.hist(err_int_lsb, bins=60, color="#2563eb", alpha=0.8, edgecolor="white", linewidth=0.3)
    ax1.axvline(mean_lsb, color="#dc2626", linestyle="--", linewidth=0.9,
                label=f"média = {mean_lsb:.2f} LSB (RMSE = {rmse_lsb:.2f} LSB)")
    ax1.set_title("Distribuição do erro y_fpga − y_float (regime interno)")
    ax1.set_xlabel("Erro (LSB)  [1 LSB = 2⁻¹⁶]")
    ax1.set_ylabel("Contagem de amostras")
    ax1.legend(loc="upper right", fontsize=8)
    _estilizar_eixo(ax1)

    q = res["quantizacao"]
    err_h_lsb = q["err_h"] / Q1516_LSB
    ax2.plot(np.arange(len(err_h_lsb)), err_h_lsb, color="#ea580c", linewidth=0.9, label="h_q15.16 − h_float")
    ax2.axhline(0.5, color="#dc2626", linestyle="--", linewidth=0.9, label="±0,5 LSB (limite de arredondamento)")
    ax2.axhline(-0.5, color="#dc2626", linestyle="--", linewidth=0.9)
    ax2.set_ylim(-0.62, 0.72)
    ax2.set_title("Erro de quantização dos coeficientes h[k]")
    ax2.set_xlabel("Índice k (tap)")
    ax2.set_ylabel("Erro (LSB)  [1 LSB = 2⁻¹⁶]")
    ax2.legend(loc="upper right", fontsize=8)
    _estilizar_eixo(ax2)
    salvos.append(_salvar_fig(fig4, os.path.join(pasta_saida, f"{prefixo}_04_quantizacao.png"), dpi))

    return salvos


def comparar_lote_fir(caminhos: list[str],
                      pasta_saida: Optional[str] = None,
                      dpi: int = 300) -> dict:
    """Analisa vários bundles .mrph de FIR em lote e gera tabela + gráficos comparativos."""
    resultados: list[tuple[str, dict, dict]] = []
    for path in caminhos:
        bundle = dsp.parse_mrph_bundle(path)
        res = analisar_bundle_fir(bundle, path=path)
        resultados.append((path, bundle, res))

    # Ordena por N_taps e nome da janela para apresentação limpa
    resultados.sort(key=lambda item: (item[2]["params"]["n_taps"], item[2]["params"]["nome_janela"]))

    linhas: list[dict] = []
    for path, _bundle, res in resultados:
        p = res["params"]
        mq = res["metricas_q1516"]
        mt = res["metricas_tempo_float"]
        mi = res["metricas_tempo_interno"]
        q = res["quantizacao"]
        ov = res["overflow"]
        esp = res["espectro"]
        rh = res["resposta_h"]
        linhas.append({
            "arquivo": os.path.basename(path),
            "janela": p["nome_janela"],
            "n_taps": p["n_taps"],
            "fc_hz": p["fc_hz"],
            "fs_hz": p["fs_hz"],
            "atraso_grupo_am": p["atraso_grupo_amostras"],
            "atraso_grupo_ms": round(p["atraso_grupo_ms"], 3),
            "fpga_vs_q1516_iguais": f"{mq['iguais']}/{mq['n']}",
            "fpga_vs_q1516_max_lsb": mq["max_diff_lsb"],
            "tempo_max_err_float": mt["max_abs_error"],
            "tempo_rmse_float": mt["rms_error"],
            "tempo_sqnr_db": mt["snr_db"],
            "interno_rmse_float": mi["rms_error"],
            "interno_sqnr_db": mi["snr_db"],
            "coef_max_err_h": q["max_err_h"],
            "dentro_tolerancia": q["y_dentro_tolerancia"],
            "saturacoes_q1516": ov["y_saturadas_q1516"],
            "acc_bits_usados": ov["acc_bits_usados"],
            "freq_snr_db": esp["metricas"]["snr_db"],
            "atenuacao_ruido_db": esp["atenuacao_stopband_fpga_db"],
            "H_stopband_q1516_db": rh["sb_atten_q1516_db"] if rh else float("nan"),
        })

    arquivos_gerados: list[str] = []
    if pasta_saida:
        os.makedirs(pasta_saida, exist_ok=True)

        # CSV
        csv_path = os.path.join(pasta_saida, "tabela_comparativa_fir.csv")
        if linhas:
            with open(csv_path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(linhas[0].keys()))
                w.writeheader()
                w.writerows(linhas)
            arquivos_gerados.append(csv_path)

        # Markdown
        md_path = os.path.join(pasta_saida, "tabela_comparativa_fir.md")
        md_lines = [
            "# Comparativo Consolidado — Filtro FIR (DE1-SoC · Q15.16 vs float64)",
            "",
            "| Janela | Taps (N) | Atraso grupo | FPGA×Q15.16 | Máx erro (float64) | RMSE (float64) | SQNR (dB) | Máx erro h[k] | Saturações | Atenuação ruído (dB) |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
        ]
        for r in linhas:
            md_lines.append(
                f"| **{r['janela']}** | {r['n_taps']} | {r['atraso_grupo_am']:.0f} am. ({r['atraso_grupo_ms']:.2f} ms) | "
                f"{r['fpga_vs_q1516_max_lsb']} LSB | `{r['tempo_max_err_float']:.3e}` | `{r['tempo_rmse_float']:.3e}` | "
                f"**{r['tempo_sqnr_db']:.2f}** | `{r['coef_max_err_h']:.3e}` | {r['saturacoes_q1516']} | **{r['atenuacao_ruido_db']:.2f}** |"
            )
        with open(md_path, "w", encoding="utf-8") as f:
            f.write("\n".join(md_lines) + "\n")
        arquivos_gerados.append(md_path)

        # Gráfico comparativo sobreposto das respostas |H(f)| e espectros |Y_fpga(f)|
        cores = ["#2563eb", "#16a34a", "#ea580c", "#9333ea", "#dc2626"]

        fig_h = Figure(figsize=(10.5, 6.5), dpi=dpi)
        ax_full, ax_zoom = fig_h.subplots(2, 1)
        fc_ref = None
        for idx, (_p, _b, res) in enumerate(resultados):
            rh = res["resposta_h"]
            if rh is None:
                continue
            p = res["params"]
            fc_ref = p["fc_hz"]
            cor = cores[idx % len(cores)]
            lbl = f"{p['nome_janela']} (N={p['n_taps']})"
            ax_full.plot(rh["freqs"], rh["mag_q1516_db"], color=cor, linewidth=1.1, label=lbl)
            ax_zoom.plot(rh["freqs"], rh["mag_q1516_db"], color=cor, linewidth=1.2, label=lbl)
        if fc_ref:
            ax_full.axvline(fc_ref, color="#111827", linestyle="--", linewidth=0.9, label=f"fc = {fc_ref:g} Hz")
            ax_zoom.axvline(fc_ref, color="#111827", linestyle="--", linewidth=0.9, label=f"fc = {fc_ref:g} Hz")
            ax_zoom.set_xlim(max(0.0, fc_ref - 1500.0), fc_ref + 2500.0)
        ax_full.set_ylim(-120, 5)
        ax_full.set_title("Resposta em Frequência |H_q15.16(f)| — Comparação entre Janelas")
        ax_full.set_ylabel("Magnitude (dB)")
        ax_full.legend(loc="upper right", fontsize=8)
        _estilizar_eixo(ax_full)

        ax_zoom.set_ylim(-100, 5)
        ax_zoom.set_title("Zoom na Banda de Transição")
        ax_zoom.set_xlabel("Frequência (Hz)")
        ax_zoom.set_ylabel("Magnitude (dB)")
        ax_zoom.legend(loc="upper right", fontsize=8)
        _estilizar_eixo(ax_zoom)
        arquivos_gerados.append(_salvar_fig(fig_h, os.path.join(pasta_saida, "comparativo_janelas_H.png"), dpi))

        # Espectro de saída sobreposto das janelas sobre o áudio (em dBFS, FS=1.0)
        fig_s = Figure(figsize=(10.5, 5.2), dpi=dpi)
        ax_s = fig_s.add_subplot(111)
        if resultados:
            esp0 = resultados[0][2]["espectro"]
            ax_s.plot(esp0["freqs"], esp0["X_dbfs"],
                      color="#94a3b8", alpha=0.45, linewidth=0.7, label="Entrada |X(f)|")
        for idx, (_p, _b, res) in enumerate(resultados):
            p = res["params"]
            esp = res["espectro"]
            rh = res["resposta_h"]
            cor = cores[idx % len(cores)]
            if rh is not None:
                lbl = f"{p['nome_janela']} (N={p['n_taps']}, |H| stop: {rh['sb_atten_q1516_db']:.1f} dB)"
            else:
                lbl = f"{p['nome_janela']} (N={p['n_taps']})"
            ax_s.plot(esp["freqs"], esp["Y_fpga_dbfs"],
                      color=cor, alpha=0.85, linewidth=0.85, label=lbl)
        if fc_ref:
            ax_s.axvline(fc_ref, color="#111827", linestyle="--", linewidth=0.9, label=f"fc = {fc_ref:g} Hz")
        ax_s.set_title("Comparação Espectral das Saídas da FPGA (Q15.16)")
        ax_s.set_xlabel("Frequência (Hz)")
        ax_s.set_ylabel("Magnitude (dBFS)")
        ax_s.legend(loc="upper right", fontsize=8)
        _estilizar_eixo(ax_s)
        arquivos_gerados.append(_salvar_fig(fig_s, os.path.join(pasta_saida, "comparativo_janelas_espectro.png"), dpi))

        # Também salva relatório individual de cada bundle
        for path, bundle, res in resultados:
            base = os.path.splitext(os.path.basename(path))[0]
            rep_path = os.path.join(pasta_saida, f"{base}_relatorio.txt")
            with open(rep_path, "w", encoding="utf-8") as f:
                f.write(formatar_relatorio_fir(res, bundle, path=path))
            arquivos_gerados.append(rep_path)

    return {
        "linhas": linhas,
        "resultados": resultados,
        "arquivos_gerados": arquivos_gerados,
    }

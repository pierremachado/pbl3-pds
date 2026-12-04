"""mrph_fft_analyzer.py — lógica pura (sem Tkinter) de análise de bundles .mrph de FFT.

Responsável por validar bundles .mrph de FFT (seções x e X), recomputar a FFT
de referência em NumPy, calcular métricas numéricas (FPGA × NumPy) e formatar
relatórios de comparação.
"""
from __future__ import annotations

import datetime as _dt
from typing import Optional

import numpy as np

import dsp_core as dsp


FFT_MODES = ("magnitude", "real", "imag")


def validar_bundle_fft(bundle: dict) -> None:
    """Recusa, com mensagem clara, o que não é bundle de FFT."""
    title = bundle.get("title", "").lower()
    names = {s["name"] for s in bundle["sections"]}
    if names >= {"x", "X"}:
        return
    if "fir" in title or (names >= {"x", "y"} and "X" not in names):
        raise ValueError(
            "Este é um bundle de Filtro FIR (seções x, y). "
            "Abra-o na janela 'Analisar FIR (.mrph)' do Morphe."
        )
    if "fft" in title and names >= {"x", "y_raw", "y"}:
        raise ValueError(
            "Este é um dump de depuração do servidor (seções x, y_raw, y). "
            "Para comparar, salve o bundle pela janela da FFT: ele traz as "
            "seções x e X."
        )
    raise ValueError(
        f"Este bundle não é de FFT. title={bundle.get('title')!r}, "
        f"sections={sorted(names)}. Esperado: as seções x e X, como a "
        "janela da FFT salva."
    )


def analisar_bundle_fft(bundle: dict, mode: str = "magnitude") -> dict:
    """Recomputa a FFT em NumPy sobre x[n] do bundle e compara com X[k] da FPGA.

    Retorna dict com arrays (n_input, x_input, n_output, y_fpga, y_python,
    error), cmp_label, n_fft e metrics.
    """
    validar_bundle_fft(bundle)

    x_sec = dsp.section_by_name(bundle, "x")
    X_sec = dsp.section_by_name(bundle, "X")
    x = x_sec["data"]
    X_fpga = X_sec["data"]
    n_fft = len(X_fpga)

    X_python = dsp.recompute_fft_numpy(x, n_fft=n_fft)

    if mode == "magnitude":
        a = np.abs(X_fpga)
        b_ref = np.abs(X_python)
        cmp_label = "|X[k]|"
    elif mode == "real":
        a = X_fpga.real
        b_ref = X_python.real
        cmp_label = "Re{X[k]}"
    elif mode == "imag":
        a = X_fpga.imag
        b_ref = X_python.imag
        cmp_label = "Im{X[k]}"
    else:
        raise ValueError(f"modo FFT inválido: {mode!r}")

    metrics = dsp.compute_error_metrics(a, b_ref)

    return {
        "mode": mode,
        "cmp_label": cmp_label,
        "n_fft": n_fft,
        "n_input": x_sec["n"],
        "x_input": x,
        "n_output": np.arange(len(a), dtype=np.int64),
        "y_fpga": a,
        "y_python": b_ref,
        "error": a - b_ref,
        "metrics": metrics,
    }


def formatar_relatorio_fft(resultado: dict, bundle: dict,
                           path: Optional[str] = None) -> str:
    """Formata relatório textual completo da comparação FFT (FPGA × NumPy)."""
    m = resultado["metrics"]
    x_sec = dsp.section_by_name(bundle, "x")

    snr = m["snr_db"]
    if snr == float("inf"):
        snr_str = "infinito (FPGA idêntica a NumPy)"
    elif snr == float("-inf"):
        snr_str = "-inf (referência praticamente zero)"
    else:
        snr_str = f"{snr:.4f} dB"

    rel = m["max_rel_error"]
    rel_str = (
        "n/a" if np.isnan(rel)
        else f"{rel:.6g} (em índice {m['max_rel_index']})"
    )

    ts = _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        "# RELATORIO DE COMPARACAO MORPHE (FFT)",
        f"# gerado: {ts}",
        f"# bundle: {path or '-'}",
        f"# bundle_saved: {bundle.get('saved', '-')}",
        f"# bundle_title: {bundle.get('title', '-')}",
        "# tipo: fft",
        f"# fft_mode: {resultado['mode']}",
        f"# sinal_entrada: {x_sec.get('description', '-')}",
        f"# fs_entrada: {x_sec.get('fs', 1.0)}",
        f"# n_amostras_entrada: {len(x_sec['data'])}",
        "",
        "## METRICAS (FPGA vs NumPy)",
        f"n_amostras_comparadas:  {m['n']}",
        f"erro_abs_max:           {m['max_abs_error']:.10g}",
        f"erro_rms:               {m['rms_error']:.10g}",
        f"snr_db:                 {snr_str}",
        f"erro_rel_max:           {rel_str}",
        f"norma_referencia:       {m['norm_ref']:.10g}",
        f"norma_diferenca:        {m['norm_diff']:.10g}",
        "",
        "## ARRAYS (k  fpga  numpy  erro)",
    ]

    n_out = resultado["n_output"]
    y_fpga = resultado["y_fpga"]
    y_py = resultado["y_python"]
    err = resultado["error"]
    for i in range(len(n_out)):
        lines.append(
            f"{int(n_out[i])}\t{float(y_fpga[i]):.8e}\t"
            f"{float(y_py[i]):.8e}\t{float(err[i]):.8e}"
        )

    return "\n".join(lines) + "\n"

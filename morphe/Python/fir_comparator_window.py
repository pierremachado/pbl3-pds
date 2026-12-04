"""fir_comparator_window.py — janela dedicada de análise de bundles .mrph de Filtro FIR.

Consome `mrph_fir_analyzer.py` (lógica pura) e `morphe_theme.py`, mantendo a
análise de FIR completamente separada do comparador de FFT (`comparator_window.py`).

Funcionalidades:
  - Abre bundles .mrph salvos pela janela do Filtro FIR (seções x, y, y_ref)
  - Compara FPGA (Q15.16) × referência Q15.16 (bit-a-bit)
  - Compara FPGA (Q15.16) × referência float64 no tempo e na frequência
  - Analisa resposta do filtro H_float(f) × H_q15.16(f), quantização e overflow
  - Exporta relatório completo (.txt), 4 gráficos em 300 DPI e comparação em lote
"""
from __future__ import annotations

import os
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from typing import Optional

import numpy as np

import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg

import dsp_core as dsp
import morphe_theme as theme
import mrph_fir_analyzer as fir_an
from plot_toolbar import PlotToolbar
from popout_helper import open_or_focus, refresh_all


_COLOR_INPUT  = dsp.COLOR_X     # azul — x[n]
_COLOR_FPGA   = dsp.COLOR_Y     # verde — FPGA Q15.16
_COLOR_REF    = "#dc2626"       # vermelho — referência software
_COLOR_ERROR  = "#ea580c"       # laranja — erro


class FirComparatorWindow(tk.Toplevel):
    def __init__(self, master, initial_path: Optional[str] = None):
        super().__init__(master)
        self.title("Morphe — Analisador FIR (.mrph FPGA × Q15.16 / float64)")
        self.geometry("1340x860")
        self.configure(bg=theme.COLORS["bg"])
        theme.setup_styles(self)

        self.path: Optional[str] = None
        self.bundle: Optional[dict] = None
        self.resultado: Optional[dict] = None
        self._popouts: dict = {}

        self.var_view = tk.StringVar(value="tempo_float")
        self.var_zoom = tk.BooleanVar(value=True)

        # Barra de status
        self.status = tk.StringVar(
            value="Pronto. Abra um bundle FIR (.mrph) ou compare vários em lote."
        )
        theme.make_status_bar(self, self.status).pack(side="bottom", fill="x")

        root = ttk.Frame(self, style="Main.TFrame", padding=12)
        root.pack(fill="both", expand=True)

        # Sidebar esquerda rolável
        sidebar_outer = ttk.Frame(root, style="Main.TFrame", width=375)
        sidebar_outer.pack(side="left", fill="y", padx=(0, 12))
        sidebar_outer.pack_propagate(False)
        sidebar = self._sidebar_rolavel(sidebar_outer)
        self._build_sidebar(sidebar)

        # Área de gráficos à direita
        plot_area = ttk.Frame(root, style="Main.TFrame")
        plot_area.pack(side="right", fill="both", expand=True)
        self._build_plot_area(plot_area)

        if initial_path and os.path.isfile(initial_path):
            self.after(50, lambda: self.load_path(initial_path))

    # ------------------------------------------------------------------
    # Sidebar rolável
    # ------------------------------------------------------------------

    def _sidebar_rolavel(self, parent: ttk.Frame) -> ttk.Frame:
        canvas = tk.Canvas(parent, background=theme.COLORS["bg"],
                           highlightthickness=0, bd=0)
        barra = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=barra.set)
        canvas.pack(side="left", fill="both", expand=True)

        inner = ttk.Frame(canvas, style="Main.TFrame")
        item = canvas.create_window((0, 0), window=inner, anchor="nw")

        def ajusta(_ev=None):
            canvas.itemconfigure(item, width=canvas.winfo_width())
            canvas.configure(scrollregion=canvas.bbox("all"))
            precisa = inner.winfo_reqheight() > canvas.winfo_height()
            if precisa and not barra.winfo_ismapped():
                barra.pack(side="right", fill="y")
            elif not precisa and barra.winfo_ismapped():
                barra.pack_forget()
                canvas.yview_moveto(0)

        inner.bind("<Configure>", ajusta)
        canvas.bind("<Configure>", ajusta)

        def roda(ev):
            if not barra.winfo_ismapped():
                return
            passo = -1 if (getattr(ev, "num", 0) == 4 or ev.delta > 0) else 1
            canvas.yview_scroll(passo, "units")

        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            canvas.bind(seq, roda)
            inner.bind(seq, roda)

        return inner

    # ------------------------------------------------------------------
    # Construção da sidebar
    # ------------------------------------------------------------------

    def _build_sidebar(self, parent: ttk.Frame):
        # ── Card: Arquivo ──
        fbox = ttk.LabelFrame(
            parent, text=" Bundle FIR (.mrph) ",
            style="Card.TLabelframe",
            padding=(14, 12, 14, 14),
        )
        fbox.pack(fill="x", pady=(0, 10))

        self.var_path = tk.StringVar(value="(nenhum)")
        tk.Label(
            fbox, textvariable=self.var_path,
            background=theme.COLORS["card_bg"],
            foreground=theme.COLORS["text_muted"],
            font=("TkDefaultFont", 9),
            wraplength=315, justify="left", anchor="w",
        ).pack(fill="x", pady=(0, 8))

        self.btn_open = ttk.Button(
            fbox, text="Abrir bundle FIR (.mrph)…",
            style="Primary.TButton",
            command=self._on_open,
        )
        self.btn_open.pack(fill="x", pady=(0, 5))

        self.btn_batch = ttk.Button(
            fbox, text="Comparar vários .mrph em lote…",
            style="Secondary.TButton",
            command=self._on_batch_compare,
        )
        self.btn_batch.pack(fill="x")

        # ── Card: Parâmetros detectados ──
        ibox = ttk.LabelFrame(
            parent, text=" Parâmetros do Filtro ",
            style="Card.TLabelframe",
            padding=(14, 12, 14, 14),
        )
        ibox.pack(fill="x", pady=(0, 10))
        ibox.columnconfigure(0, minsize=95)
        ibox.columnconfigure(1, weight=1)

        self.var_janela = tk.StringVar(value="—")
        self.var_fc_fs  = tk.StringVar(value="—")
        self.var_delay  = tk.StringVar(value="—")
        self.var_descr  = tk.StringVar(value="—")

        for i, (label, var, wrap) in enumerate([
            ("Janela / N:",   self.var_janela, None),
            ("fc / fs:",      self.var_fc_fs,  None),
            ("Atraso grupo:", self.var_delay,  None),
            ("Entrada:",      self.var_descr,  215),
        ]):
            ttk.Label(ibox, text=label, style="Card.TLabel").grid(
                row=i, column=0, sticky="nw", pady=2)
            lbl = tk.Label(
                ibox, textvariable=var,
                background=theme.COLORS["card_bg"],
                foreground=theme.COLORS["text"],
                font=("TkDefaultFont", 9),
                anchor="w", justify="left",
            )
            if wrap:
                lbl.configure(wraplength=wrap)
            lbl.grid(row=i, column=1, sticky="w", pady=2)

        # ── Card: Visualização ──
        vbox = ttk.LabelFrame(
            parent, text=" Visualização ",
            style="Card.TLabelframe",
            padding=(14, 12, 14, 14),
        )
        vbox.pack(fill="x", pady=(0, 10))

        for label, value in [
            ("Tempo: FPGA × float64",          "tempo_float"),
            ("Tempo: FPGA × Q15.16 (bit-a-bit)", "tempo_q1516"),
            ("Frequência: |Y_fpga| × |Y_float|", "freq_sinal"),
            ("Filtro H(f): float64 × Q15.16",  "filtro_h"),
        ]:
            ttk.Radiobutton(
                vbox, text=label,
                variable=self.var_view, value=value,
                command=self._redraw_plots,
                style="Card.TCheckbutton",
            ).pack(anchor="w", pady=1)

        ttk.Checkbutton(
            vbox, text="Zoom no trecho útil (sem picos de borda)",
            variable=self.var_zoom,
            command=self._redraw_plots,
            style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(6, 0))

        # ── Card: Métricas ──
        mbox = ttk.LabelFrame(
            parent, text=" Validação Numérica (Q15.16 · float64) ",
            style="Card.TLabelframe",
            padding=(14, 12, 14, 14),
        )
        mbox.pack(fill="x", pady=(0, 10))
        mbox.columnconfigure(0, minsize=122)
        mbox.columnconfigure(1, weight=1)

        self.var_m_bit   = tk.StringVar(value="—")
        self.var_m_tmax  = tk.StringVar(value="—")
        self.var_m_trms  = tk.StringVar(value="—")
        self.var_m_sqnr  = tk.StringVar(value="—")
        self.var_m_h     = tk.StringVar(value="—")
        self.var_m_fsnr  = tk.StringVar(value="—")
        self.var_m_sb    = tk.StringVar(value="—")
        self.var_m_ovf   = tk.StringVar(value="—")

        rows = [
            ("FPGA × Q15.16",   self.var_m_bit),
            ("Máx err (flt64)", self.var_m_tmax),
            ("RMSE (flt64)",    self.var_m_trms),
            ("SQNR tempo",      self.var_m_sqnr),
            ("Quant. coef. h",  self.var_m_h),
            ("SNR espectro",    self.var_m_fsnr),
            ("Aten. ruído",     self.var_m_sb),
            ("Overflow / Acc",  self.var_m_ovf),
        ]
        for i, (label, var) in enumerate(rows):
            ttk.Label(mbox, text=label, style="Card.TLabel").grid(
                row=i, column=0, sticky="nw", pady=2)
            tk.Label(
                mbox, textvariable=var,
                background=theme.COLORS["card_bg"],
                foreground=theme.COLORS["text"],
                font=("TkDefaultFont", 9, "bold"),
                anchor="w", justify="left", wraplength=200,
            ).grid(row=i, column=1, sticky="w", padx=(6, 0), pady=2)

        # ── Card: Exportação ──
        ebox = ttk.LabelFrame(
            parent, text=" Exportar para Apresentação ",
            style="Card.TLabelframe",
            padding=(14, 12, 14, 14),
        )
        ebox.pack(fill="x", pady=(0, 10))

        self.btn_export_txt = ttk.Button(
            ebox, text="Exportar relatório completo (.txt)",
            style="Secondary.TButton",
            command=self._on_export_report, state="disabled",
        )
        self.btn_export_txt.pack(fill="x", pady=(0, 5))

        self.btn_export_pngs = ttk.Button(
            ebox, text="Exportar 4 gráficos (300 DPI)…",
            style="Outline.TButton",
            command=self._on_export_graphs, state="disabled",
        )
        self.btn_export_pngs.pack(fill="x")

    # ------------------------------------------------------------------
    # Área de gráficos
    # ------------------------------------------------------------------

    def _build_plot_area(self, parent: ttk.Frame):
        header = theme.make_plot_header_bar(parent, items=[
            ("Painel 1 (Topo)",     lambda: self._popout_one(1)),
            ("Painel 2 (Meio)",     lambda: self._popout_one(2)),
            ("Painel 3 (Inferior)", lambda: self._popout_one(3)),
        ])
        header.pack(fill="x", pady=(0, 6))

        self.fig = Figure(figsize=(7.5, 8.0), dpi=100)
        self.fig.patch.set_facecolor(theme.COLORS["bg"])
        self.ax1 = self.fig.add_subplot(311)
        self.ax2 = self.fig.add_subplot(312)
        self.ax3 = self.fig.add_subplot(313)

        self.canvas = FigureCanvasTkAgg(self.fig, master=parent)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.toolbar = PlotToolbar(self.canvas)

        theme.draw_empty_axes(
            self.ax1,
            "Abra um bundle FIR (.mrph) para validar\nFPGA (Q15.16) × Software (Q15.16 e float64)")
        theme.draw_empty_axes(self.ax2, "Comparação FPGA × Referência")
        theme.draw_empty_axes(self.ax3, "Erro numérico")
        self.fig.tight_layout()
        self.canvas.draw_idle()

    # ------------------------------------------------------------------
    # Abertura e análise (em thread para bundles grandes de 352k amostras)
    # ------------------------------------------------------------------

    def _set_busy(self, busy: bool):
        st = "disabled" if busy else "normal"
        self.btn_open.config(state=st)
        self.btn_batch.config(state=st)
        if not busy and self.resultado is not None:
            self.btn_export_txt.config(state="normal")
            self.btn_export_pngs.config(state="normal")
        else:
            self.btn_export_txt.config(state="disabled")
            self.btn_export_pngs.config(state="disabled")

    def _on_open(self):
        path = filedialog.askopenfilename(
            title="Abrir bundle FIR (.mrph)",
            filetypes=[("Morphe bundle", "*.mrph"), ("Todos", "*.*")],
        )
        if not path:
            return
        self.load_path(path)

    def load_path(self, path: str):
        self._set_busy(True)
        self.status.set(f"Analisando {os.path.basename(path)} (Q15.16 + float64 + espectro)...")

        def worker():
            try:
                bundle = dsp.parse_mrph_bundle(path)
                fir_an.validar_bundle_fir(bundle)
                res = fir_an.analisar_bundle_fir(bundle, path=path)
                self.after(0, lambda: self._on_loaded_ok(path, bundle, res))
            except Exception as e:
                self.after(0, lambda err=e: self._on_error("Erro ao abrir bundle FIR", err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_loaded_ok(self, path: str, bundle: dict, res: dict):
        self.path = path
        self.bundle = bundle
        self.resultado = res

        p = res["params"]
        x_sec = dsp.section_by_name(bundle, "x")

        self.var_path.set(os.path.basename(path))
        self.var_janela.set(f"{p['nome_janela']}  ({p['n_taps']} taps)")
        fc_txt = f"{p['fc_hz']:g} Hz" if p["fc_hz"] else "—"
        self.var_fc_fs.set(f"fc={fc_txt} · fs={p['fs_hz']:g} Hz")
        self.var_delay.set(f"{p['atraso_grupo_amostras']:.0f} am. ({p['atraso_grupo_ms']:.2f} ms)")
        self.var_descr.set(x_sec.get("description", "—"))

        self._update_metrics_ui()
        self._redraw_plots()
        self._set_busy(False)
        self.status.set(
            f"Carregado: {os.path.basename(path)} | {p['nome_janela']} (N={p['n_taps']}) | "
            f"SQNR={res['metricas_tempo_float']['snr_db']:.2f} dB"
        )

    def _on_error(self, title: str, err: Exception):
        self._set_busy(False)
        self.status.set("Erro na análise — ver mensagem.")
        messagebox.showerror(title, str(err))

    # ------------------------------------------------------------------
    # Atualização das métricas
    # ------------------------------------------------------------------

    def _update_metrics_ui(self):
        r = self.resultado
        if r is None:
            return
        mq = r["metricas_q1516"]
        mt = r["metricas_tempo_float"]
        mi = r["metricas_tempo_interno"]
        q = r["quantizacao"]
        ov = r["overflow"]
        esp = r["espectro"]

        if mq["iguais"] == mq["n"]:
            self.var_m_bit.set(f"{mq['iguais']}/{mq['n']} (0 LSB ✓)")
        else:
            self.var_m_bit.set(f"{mq['iguais']}/{mq['n']} (máx {mq['max_diff_lsb']} LSB)")

        self.var_m_tmax.set(f"{mt['max_abs_error']:.3e} (int: {mi['max_abs_error']:.2e})")
        self.var_m_trms.set(f"{mt['rms_error']:.3e} (int: {mi['rms_error']:.2e})")
        self.var_m_sqnr.set(f"{mt['snr_db']:.2f} dB (int: {mi['snr_db']:.2f} dB)")

        ok_h = "✓" if q["h_dentro_meio_lsb"] else "!"
        self.var_m_h.set(f"máx {q['max_err_h']:.2e} (≤0,5 LSB {ok_h})")
        self.var_m_fsnr.set(f"{esp['metricas']['snr_db']:.2f} dB")

        if not np.isnan(esp["atenuacao_stopband_fpga_db"]) and esp["f_stopband_hz"] > 0:
            self.var_m_sb.set(
                f"{esp['atenuacao_stopband_fpga_db']:.2f} dB (≥{esp['f_stopband_hz']:.0f} Hz)"
            )
        else:
            self.var_m_sb.set("—")

        ok_ov = "✓" if (ov["y_saturadas_q1516"] == 0 and not ov["acc_overflow"]) else "!"
        self.var_m_ovf.set(
            f"{ov['y_saturadas_q1516']} sat. · Acc {ov['acc_bits_usados']}/{ov['acc_bits_hw']-1}b {ok_ov}"
        )

    # ------------------------------------------------------------------
    # Desenho dos 3 subplots
    # ------------------------------------------------------------------

    def _draw_panel(self, ax, panel_idx: int):
        r = self.resultado
        if r is None:
            return
        ax.clear()
        view = self.var_view.get()
        p = r["params"]
        fs = p["fs_hz"]

        if view in ("tempo_float", "tempo_q1516"):
            if self.var_zoom.get():
                zi, zf = r["zoom"]
                tag_z = f"zoom {zi}..{zf}"
            else:
                zi, zf = 0, len(r["n"])
                tag_z = f"completo N={len(r['n'])}"

            n_seg = r["n"][zi:zf]
            t_axis = (1000.0 * n_seg / fs) if fs > 1.0 else n_seg.astype(np.float64)
            xlabel = "Tempo (ms)" if fs > 1.0 else "n"

            if panel_idx == 1:
                ax.plot(t_axis, r["x"][zi:zf], color=_COLOR_INPUT, linewidth=0.9)
                ax.set_title(f"Entrada x[n] ({tag_z})", fontsize=9)
                ax.set_xlabel(xlabel)
                ax.set_ylabel("x[n]")
            elif panel_idx == 2:
                ax.plot(t_axis, r["y_fpga"][zi:zf], color=_COLOR_FPGA, linewidth=1.1, label="FPGA (Q15.16)")
                if view == "tempo_float":
                    ax.plot(t_axis, r["y_ref_float"][zi:zf], color=_COLOR_REF,
                            linewidth=0.9, linestyle="--", label="Referência float64")
                    ax.set_title(f"Saída FPGA × Referência float64 ({p['nome_janela']}, N={p['n_taps']})", fontsize=9)
                else:
                    ax.plot(t_axis, r["y_ref_q1516"][zi:zf], color=_COLOR_REF,
                            linewidth=0.9, linestyle="--", label="Referência Q15.16")
                    ax.set_title(f"Saída FPGA × Referência Q15.16 ({p['nome_janela']}, N={p['n_taps']})", fontsize=9)
                ax.set_xlabel(xlabel)
                ax.set_ylabel("y[n]")
                ax.legend(fontsize=8, loc="upper right")
            else:
                if view == "tempo_float":
                    err = r["erro_tempo_float"][zi:zf]
                    ax.plot(t_axis, err, color=_COLOR_ERROR, linewidth=0.8)
                    ax.set_title(
                        f"Erro (FPGA − float64) | máx trecho = {np.max(np.abs(err)):.3e} | "
                        f"RMSE global = {r['metricas_tempo_float']['rms_error']:.3e}",
                        fontsize=9,
                    )
                    ax.set_ylabel("erro")
                else:
                    err_lsb = r["erro_tempo_lsb"][zi:zf]
                    ax.plot(t_axis, err_lsb, color=_COLOR_ERROR, linewidth=0.9)
                    ax.set_title(
                        f"Erro bit-a-bit (FPGA − Q15.16) | máx = {r['metricas_q1516']['max_diff_lsb']} LSB",
                        fontsize=9,
                    )
                    ax.set_ylabel("erro (LSB)")
                ax.set_xlabel(xlabel)
            ax.axhline(0, color=theme.COLORS["axis"], linewidth=0.6)

        elif view == "freq_sinal":
            esp = r["espectro"]
            freqs = esp["freqs"]
            eps = 1e-12
            if panel_idx == 1:
                ax.plot(freqs, 20.0 * np.log10(esp["X_mag"] + eps),
                        color=_COLOR_INPUT, alpha=0.55, linewidth=0.7, label="|X(f)| Entrada")
                ax.plot(freqs, 20.0 * np.log10(esp["Y_fpga_mag"] + eps),
                        color=_COLOR_FPGA, alpha=0.9, linewidth=0.85, label="|Y_fpga(f)| Saída")
                if p["fc_hz"]:
                    ax.axvline(p["fc_hz"], color=_COLOR_REF, linestyle="--", linewidth=0.9,
                               label=f"fc = {p['fc_hz']:g} Hz")
                ax.set_title(
                    f"Espectro Entrada × Saída FPGA (atenuação ruído: {esp['atenuacao_stopband_fpga_db']:.2f} dB)",
                    fontsize=9,
                )
                ax.set_xlabel("Frequência (Hz)")
                ax.set_ylabel("Magnitude (dB)")
                ax.legend(fontsize=8, loc="upper right")
            elif panel_idx == 2:
                ax.plot(freqs, 20.0 * np.log10(esp["Y_fpga_mag"] + eps),
                        color=_COLOR_FPGA, linewidth=0.9, label="|Y_fpga(f)| Q15.16")
                ax.plot(freqs, 20.0 * np.log10(esp["Y_float_mag"] + eps),
                        color=_COLOR_REF, linewidth=0.8, linestyle="--", alpha=0.85, label="|Y_float(f)| float64")
                ax.set_title("Comparação Espectral: FPGA (Q15.16) × Referência float64", fontsize=9)
                ax.set_xlabel("Frequência (Hz)")
                ax.set_ylabel("Magnitude (dB)")
                ax.legend(fontsize=8, loc="upper right")
            else:
                ax.plot(freqs, np.abs(esp["erro_mag"]), color=_COLOR_ERROR, linewidth=0.8)
                ax.set_title(
                    f"Erro Espectral ||Y_fpga(f)| − |Y_float(f)|| | máx = {esp['metricas']['max_abs_error']:.3e} | "
                    f"SNR = {esp['metricas']['snr_db']:.2f} dB",
                    fontsize=9,
                )
                ax.set_xlabel("Frequência (Hz)")
                ax.set_ylabel("erro |Y(f)|")

        elif view == "filtro_h":
            rh = r["resposta_h"]
            if rh is None:
                theme.draw_empty_axes(ax, "Modo Bypass (sem coeficientes de filtro FIR)")
                return
            if panel_idx == 1:
                k = np.arange(len(r["h_float"]))
                ax.plot(k, r["h_float"], color=_COLOR_REF, linewidth=1.1, label="h[k] float64")
                ax.plot(k, r["h_q1516"], color=_COLOR_FPGA, linewidth=0.9, linestyle="--", label="h[k] Q15.16")
                ax.set_title(
                    f"Resposta ao Impulso h[k] ({p['nome_janela']}, N={p['n_taps']}, "
                    f"máx |Δh| = {r['quantizacao']['max_err_h']:.2e})",
                    fontsize=9,
                )
                ax.set_xlabel("k (tap)")
                ax.set_ylabel("h[k]")
                ax.legend(fontsize=8, loc="upper right")
            elif panel_idx == 2:
                ax.plot(rh["freqs"], rh["mag_float_db"], color=_COLOR_REF, linewidth=1.1, label="|H_float(f)|")
                ax.plot(rh["freqs"], rh["mag_q1516_db"], color=_COLOR_FPGA, linewidth=0.9, linestyle="--", label="|H_q15.16(f)|")
                if p["fc_hz"]:
                    ax.axvline(p["fc_hz"], color=_COLOR_INPUT, linestyle=":", linewidth=1.0,
                               label=f"fc = {p['fc_hz']:g} Hz")
                ax.set_ylim(-120, 5)
                ax.set_title(
                    f"Resposta em Frequência |H(f)| | stopband Q15.16 = {rh['sb_atten_q1516_db']:.2f} dB",
                    fontsize=9,
                )
                ax.set_xlabel("Frequência (Hz)")
                ax.set_ylabel("Magnitude (dB)")
                ax.legend(fontsize=8, loc="upper right")
            else:
                ax.plot(rh["freqs"], rh["diff_mag"], color=_COLOR_ERROR, linewidth=0.9)
                ax.set_title(
                    f"Erro de Quantização em |H(f)| | máx = {rh['max_diff_mag']:.3e} | "
                    f"RMS = {rh['rms_diff_mag']:.3e}",
                    fontsize=9,
                )
                ax.set_xlabel("Frequência (Hz)")
                ax.set_ylabel("||H_q| − |H_flt||")

        theme.style_plot_axes(ax)

    def _redraw_plots(self):
        if self.resultado is None:
            return
        self._draw_panel(self.ax1, 1)
        self._draw_panel(self.ax2, 2)
        self._draw_panel(self.ax3, 3)
        self.fig.tight_layout()
        self.canvas.draw_idle()
        refresh_all(self._popouts)

    def _popout_one(self, panel_idx: int):
        if self.resultado is None:
            messagebox.showwarning("Atenção", "Abra um bundle FIR (.mrph) antes.")
            return

        def draw(fig: Figure):
            ax = fig.add_subplot(111)
            self._draw_panel(ax, panel_idx)

        open_or_focus(
            self._popouts,
            key=f"fir_cmp_{panel_idx}",
            parent=self,
            title=f"Morphe FIR — Painel {panel_idx}",
            draw_fn=draw,
            size="1050x620",
        )

    # ------------------------------------------------------------------
    # Exportação individual e em lote
    # ------------------------------------------------------------------

    def _on_export_report(self):
        if self.resultado is None or self.bundle is None:
            return
        base, _ = os.path.splitext(os.path.basename(self.path or "fir"))
        out_path = filedialog.asksaveasfilename(
            title="Exportar relatório de validação FIR",
            defaultextension=".txt",
            initialfile=f"{base}_validacao.txt",
            filetypes=[("Texto", "*.txt"), ("Markdown", "*.md"), ("Todos", "*.*")],
        )
        if not out_path:
            return
        try:
            texto = fir_an.formatar_relatorio_fir(self.resultado, self.bundle, path=self.path)
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(texto)
            self.status.set(f"Relatório salvo: {os.path.basename(out_path)}")
            messagebox.showinfo("Exportar", f"Relatório salvo em:\n{out_path}")
        except Exception as e:
            messagebox.showerror("Erro ao exportar", str(e))

    def _on_export_graphs(self):
        if self.resultado is None:
            return
        pasta = filedialog.askdirectory(title="Escolha a pasta para salvar os 4 gráficos (300 DPI)")
        if not pasta:
            return
        self._set_busy(True)
        self.status.set("Gerando 4 gráficos em 300 DPI...")

        def worker():
            try:
                salvos = fir_an.exportar_graficos_fir(self.resultado, pasta, dpi=300)
                self.after(0, lambda: self._on_export_ok(
                    f"{len(salvos)} gráficos (300 DPI) salvos em:\n{pasta}\n\n"
                    + "\n".join(f"• {os.path.basename(p)}" for p in salvos)
                ))
            except Exception as e:
                self.after(0, lambda err=e: self._on_error("Erro ao exportar gráficos", err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_batch_compare(self):
        caminhos = filedialog.askopenfilenames(
            title="Selecione os bundles FIR (.mrph) para comparar em lote",
            filetypes=[("Morphe bundle", "*.mrph"), ("Todos", "*.*")],
        )
        if not caminhos:
            return
        pasta = filedialog.askdirectory(
            title="Escolha a pasta para salvar a tabela (.csv/.md), relatórios e gráficos comparativos"
        )
        if not pasta:
            return

        self._set_busy(True)
        self.status.set(f"Comparando {len(caminhos)} bundles FIR em lote...")

        def worker():
            try:
                lote = fir_an.comparar_lote_fir(list(caminhos), pasta_saida=pasta, dpi=300)
                arqs = lote["arquivos_gerados"]
                self.after(0, lambda: self._on_export_ok(
                    f"Comparação em lote concluída ({len(lote['linhas'])} bundles)!\n"
                    f"Arquivos gerados em {pasta}:\n\n"
                    + "\n".join(f"• {os.path.basename(p)}" for p in arqs)
                ))
            except Exception as e:
                self.after(0, lambda err=e: self._on_error("Erro na comparação em lote", err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_export_ok(self, msg: str):
        self._set_busy(False)
        self.status.set("Exportação concluída com sucesso.")
        messagebox.showinfo("Exportação concluída", msg)

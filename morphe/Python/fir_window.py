"""
fir_window.py — janela do Filtro FIR passa-baixas via FPGA (TCP).

Integra o módulo Verilog FIR.v (Q15.16, blocos de 1024 amostras via
overlap-save) e os switches físicos SW[9:7] / displays HEX5..HEX0 / LEDR[9:6] da DE1-SoC
ao aplicativo Morphe:
  - Modo sinal/arquivo no PC (OP_FIR_SIGNAL = 11): carrega .wav/.csv/.npy,
    gera sinais no SignalPanel ou usa a última captura do ADC, envia x[n]
    em Q15.16 à FPGA, recebe y[n], compara BIT A BIT com a referência em
    ponto fixo no NumPy, plota tempo + espectro e salva .wav / .mrph.
  - Modo arquivo .wav na placa (OP_FIR = 10): envia o caminho de um .wav já
    armazenado no filesystem do HPS, filtra na FPGA e salva o .wav filtrado
    na própria placa.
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
import fir_core
import morphe_theme as theme
from fft_window import _stem_signal
from morphe_config import (
    FIR_FC_DEFAULT_HZ,
    FIR_N_SAMPLES,
    FIR_N_TAPS_MAX,
    FIR_SIGNAL_N_MAX,
)
from morphe_protocol import (
    FIR_MODO_BLACK,
    FIR_MODO_HAMM,
    FIR_MODO_HANN,
    FIR_MODO_NOMES,
    FIR_MODO_OFF,
    FIR_MODO_RET,
    FIR_MODO_SW,
    build_fir_signal_request,
    build_fir_wav_request,
    decode_fir_signal_response,
    decode_fir_wav_response,
)
from plot_toolbar import PlotToolbar
from popout_helper import open_or_focus, refresh_all
from signal_panel import SignalPanel
from fir_comparator_window import FirComparatorWindow


# Timeout mínimo para filtragem FIR (áudios de 8 s com Blackman 379 taps
# levam ~40 s na FPGA a 50 MHz).
FIR_MIN_TIMEOUT_S = 180.0

_MODOS_OPCOES: list[tuple[int, str]] = [
    (FIR_MODO_SW,    FIR_MODO_NOMES[FIR_MODO_SW]),
    (FIR_MODO_RET,   FIR_MODO_NOMES[FIR_MODO_RET]),
    (FIR_MODO_HAMM,  FIR_MODO_NOMES[FIR_MODO_HAMM]),
    (FIR_MODO_BLACK, FIR_MODO_NOMES[FIR_MODO_BLACK]),
    (FIR_MODO_HANN,  FIR_MODO_NOMES[FIR_MODO_HANN]),
    (FIR_MODO_OFF,   FIR_MODO_NOMES[FIR_MODO_OFF]),
]
_ROTULO_PARA_MODO: dict[str, int] = {rotulo: cod for cod, rotulo in _MODOS_OPCOES}


def _plot_espectro_fir(ax, x_sig: Optional[dsp.Signal],
                       y_sig: Optional[dsp.Signal],
                       fc_hz: Optional[float],
                       em_db: bool) -> None:
    ax.clear()
    if x_sig is None and y_sig is None:
        theme.draw_empty_axes(ax, "Espectro |X(f)| × |Y(f)|")
        return

    ref_sig = x_sig if x_sig is not None else y_sig
    fs = float(ref_sig.fs) if (ref_sig is not None and ref_sig.fs > 0) else 1.0
    eps = 1e-12

    if x_sig is not None and x_sig.x.size > 0:
        fx, mx = fir_core.espectro_unilateral(x_sig.x, fs)
        vx = 20.0 * np.log10(mx + eps) if em_db else mx
        ax.plot(fx, vx, color=dsp.COLOR_X, alpha=0.55, linewidth=0.9,
                label="Entrada |X(f)|")

    if y_sig is not None and y_sig.x.size > 0:
        fy, my = fir_core.espectro_unilateral(y_sig.x, fs)
        vy = 20.0 * np.log10(my + eps) if em_db else my
        ax.plot(fy, vy, color=dsp.COLOR_Y, alpha=0.95, linewidth=1.0,
                label="Saída FPGA |Y(f)|")

    if fc_hz is not None and 0.0 < fc_hz < 0.5 * fs:
        ax.axvline(fc_hz, color="#dc2626", linestyle="--", linewidth=1.0,
                   label=f"fc = {fc_hz:g} Hz")

    ax.set_xlabel("Frequência (Hz)" if fs > 1.0 else "Frequência normalizada (ciclos/amostra)")
    ax.set_ylabel("Magnitude (dB)" if em_db else "Magnitude |·|/N")
    titulo = "Espectro em dB" if em_db else "Espectro de magnitude"
    ax.set_title(f"{titulo}  (fs={fs:g} Hz)", fontsize=9)
    ax.legend(loc="upper right", fontsize=8, frameon=True)
    theme.style_plot_axes(ax)


class FirWindow(tk.Toplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("Morphe — Filtro FIR via FPGA (TCP)")
        self.geometry("1340x860")
        self.configure(bg=theme.COLORS["bg"])
        theme.setup_styles(self)

        self.x_sig: Optional[dsp.Signal] = None
        self.y_sig: Optional[dsp.Signal] = None
        self.y_ref_sig: Optional[dsp.Signal] = None
        self.ultimo_modo_efetivo: Optional[int] = None
        self.ultima_fc_hz: Optional[float] = None
        self.ultimas_metricas: Optional[dict] = None
        self._popouts: dict = {}

        # Barra de status no rodapé
        self.status = tk.StringVar(
            value="Carregue/gere x[n] para filtrar via TCP ou informe um .wav na placa."
        )
        theme.make_status_bar(self, self.status).pack(side="bottom", fill="x")

        # Container principal
        root = ttk.Frame(self, style="Main.TFrame", padding=12)
        root.pack(fill="both", expand=True)

        # Sidebar esquerda com rolagem (para caber confortavelmente em telas menores)
        sidebar_outer = ttk.Frame(root, style="Main.TFrame", width=360)
        sidebar_outer.pack(side="left", fill="y", padx=(0, 12))
        sidebar_outer.pack_propagate(False)
        sidebar = self._sidebar_rolavel(sidebar_outer)
        self._build_sidebar(sidebar)

        # Área de gráficos à direita
        plot_area = ttk.Frame(root, style="Main.TFrame")
        plot_area.pack(side="right", fill="both", expand=True)
        self._build_plot_area(plot_area)

        self._redraw()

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
        # ── Informações do hardware (colapsável) ──
        hw_section = theme.CollapsibleSection(
            parent, title="Hardware FIR (FIR.v · DE1-SoC)",
            expanded=False,
        )
        hw_section.pack(fill="x", pady=(0, 6))
        hw_text = (
            f"• Blocos de {FIR_N_SAMPLES} amostras (overlap-save para sinais longos)\n"
            f"• Até {FIR_N_TAPS_MAX} taps; ponto fixo int32 Q15.16 com acumulador de 80 bits\n"
            "• Janelas: Retangular (127), Hamming (253), Blackman (379), Hanning (253)\n"
            "• Switches SW[9:7] no modo placa (esquerda → direita):\n"
            "    SW[9]=1 ON / 0 OFF (HEX5..HEX3: On / OFF)\n"
            "    SW[8:7]=00 Ret, 01 Hamm, 10 Black, 11 Hann (HEX0: r / H / b / h)\n"
            "• LEDs de status: LEDR[9]=Lendo, [8]=Processando, [7]=Gravando, [6]=Erro"
        )
        theme.make_banner(
            hw_section.body, kind="info", text=hw_text,
            wraplength=310,
        ).pack(fill="x")

        # ── Painel de geração/carregamento de x[n] ──
        self.x_panel = SignalPanel(
            parent, title="Sinal de entrada x[n]",
            on_generate=self._on_gen_x,
            default_N=1024,
            default_type="Senóide",
            max_N=FIR_N_SAMPLES,
            aceita_longo=True,
        )
        self.x_panel.pack(fill="x", pady=(4, 0))

        # ── Parâmetros do filtro FIR & Filtragem TCP ──
        op = ttk.LabelFrame(
            parent, text=" Parâmetros do Filtro FIR ",
            style="Card.TLabelframe",
            padding=(14, 12, 14, 14),
        )
        op.pack(fill="x", pady=(10, 0))

        form = ttk.Frame(op, style="Card.TFrame")
        form.pack(fill="x", pady=(0, 8))
        form.columnconfigure(0, minsize=86, weight=0)
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text="Modo / Janela", style="Card.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 6))
        self.var_modo = tk.StringVar(value=FIR_MODO_NOMES[FIR_MODO_SW])
        self.cb_modo = ttk.Combobox(
            form,
            textvariable=self.var_modo,
            values=[rot for _, rot in _MODOS_OPCOES],
            state="readonly",
        )
        self.cb_modo.grid(row=0, column=1, sticky="ew", pady=(0, 6))

        ttk.Label(form, text="fc (Hz)", style="Card.TLabel").grid(
            row=1, column=0, sticky="w", pady=(0, 6))
        self.var_fc = tk.StringVar(value=str(FIR_FC_DEFAULT_HZ))
        ttk.Entry(form, textvariable=self.var_fc).grid(
            row=1, column=1, sticky="ew", pady=(0, 6))

        self.var_magdb = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            op, text="Espectro em dB",
            variable=self.var_magdb,
            command=self._redraw_spectrum,
            style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(0, 8))

        self.btn_filtrar_sinal = ttk.Button(
            op, text="Filtrar sinal na FPGA (TCP)",
            style="Primary.TButton",
            command=self._on_filtrar_sinal,
        )
        self.btn_filtrar_sinal.pack(fill="x", pady=(0, 4))

        ttk.Button(
            op, text="Salvar áudio filtrado (.wav)",
            style="Secondary.TButton",
            command=self._on_salvar_wav,
        ).pack(fill="x", pady=(0, 4))

        ttk.Button(
            op, text="Salvar bundle (x, y, ref) em .mrph",
            style="Secondary.TButton",
            command=self._on_salvar_mrph,
        ).pack(fill="x", pady=(0, 4))

        ttk.Button(
            op, text="Abrir Analisador FIR (.mrph)",
            style="Outline.TButton",
            command=self._on_abrir_analisador_fir,
        ).pack(fill="x")

        self.var_resumo_cmp = tk.StringVar(value="")
        ttk.Label(
            op, textvariable=self.var_resumo_cmp,
            style="SectionHint.TLabel", wraplength=305, justify="left",
        ).pack(anchor="w", pady=(8, 0))

        # ── Card: Arquivo .wav local na placa (OP_FIR = 10) ──
        placa_card = ttk.LabelFrame(
            parent, text=" Arquivo .wav na Placa (OP_FIR) ",
            style="Card.TLabelframe",
            padding=(14, 12, 14, 14),
        )
        placa_card.pack(fill="x", pady=(10, 4))

        ttk.Label(
            placa_card,
            text="Filtra um .wav já salvo no filesystem da DE1-SoC usando o "
                 "modo e a fc configurados acima, gravando a saída na placa.",
            style="SectionHint.TLabel", wraplength=305, justify="left",
        ).pack(anchor="w", pady=(0, 8))

        ttk.Label(placa_card, text="Caminho na placa", style="Card.TLabel").pack(
            anchor="w", pady=(0, 2))
        self.var_path_placa = tk.StringVar(value="/root/morphe/SinalRuidoso.wav")
        ttk.Entry(placa_card, textvariable=self.var_path_placa).pack(
            fill="x", pady=(0, 8))

        self.btn_filtrar_wav = ttk.Button(
            placa_card, text="Filtrar .wav na placa",
            style="Outline.TButton",
            command=self._on_filtrar_wav_placa,
        )
        self.btn_filtrar_wav.pack(fill="x")

        self.var_out_placa = tk.StringVar(value="")
        ttk.Label(
            placa_card, textvariable=self.var_out_placa,
            style="SectionHint.TLabel", wraplength=305, justify="left",
        ).pack(anchor="w", pady=(6, 0))

    # ------------------------------------------------------------------
    # Área de plots
    # ------------------------------------------------------------------

    def _build_plot_area(self, parent: ttk.Frame):
        header = theme.make_plot_header_bar(
            parent,
            items=[
                ("x[n] (entrada)",        lambda: self._popout_one("x")),
                ("y[n] (saída FPGA)",     lambda: self._popout_one("y")),
                ("Espectro |X| × |Y|",    lambda: self._popout_one("spec")),
            ],
        )
        header.pack(fill="x", pady=(0, 6))

        self.fig = Figure(figsize=(7, 8), dpi=100)
        self.fig.patch.set_facecolor(theme.COLORS["bg"])
        self.ax_x = self.fig.add_subplot(311)
        self.ax_y = self.fig.add_subplot(312)
        self.ax_spec = self.fig.add_subplot(313)

        self.canvas = FigureCanvasTkAgg(self.fig, master=parent)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.toolbar = PlotToolbar(self.canvas)

    # ------------------------------------------------------------------
    # Render dos plots e pop-outs
    # ------------------------------------------------------------------

    def _ler_fc_opcional(self) -> Optional[float]:
        try:
            v = float(self.var_fc.get().strip().replace(",", "."))
            return v if v > 0 else None
        except ValueError:
            return None

    def _redraw(self):
        _stem_signal(self.ax_x, self.x_sig, "x[n] (entrada)", dsp.COLOR_X)
        _stem_signal(self.ax_y, self.y_sig, "y[n] (saída FIR FPGA)", dsp.COLOR_Y)
        fc_plot = self.ultima_fc_hz if self.ultima_fc_hz is not None else self._ler_fc_opcional()
        _plot_espectro_fir(self.ax_spec, self.x_sig, self.y_sig,
                           fc_plot, self.var_magdb.get())
        self.fig.tight_layout()
        self.canvas.draw_idle()
        refresh_all(self._popouts)

    def _redraw_spectrum(self):
        fc_plot = self.ultima_fc_hz if self.ultima_fc_hz is not None else self._ler_fc_opcional()
        _plot_espectro_fir(self.ax_spec, self.x_sig, self.y_sig,
                           fc_plot, self.var_magdb.get())
        self.fig.tight_layout()
        self.canvas.draw_idle()
        refresh_all(self._popouts)

    def _popout_one(self, which: str):
        if which == "x":
            if self.x_sig is None:
                messagebox.showwarning("Atenção", "x[n] ainda não foi gerado.")
                return
            def draw(fig: Figure):
                _stem_signal(fig.add_subplot(111), self.x_sig,
                             "x[n] (entrada)", dsp.COLOR_X)
            open_or_focus(self._popouts, key="fir_x", parent=self,
                          title="Morphe FIR — x[n]", draw_fn=draw, size="1000x600")
        elif which == "y":
            if self.y_sig is None:
                messagebox.showwarning("Atenção", "Sinal ainda não foi filtrado.")
                return
            def draw(fig: Figure):
                _stem_signal(fig.add_subplot(111), self.y_sig,
                             "y[n] (saída FIR FPGA)", dsp.COLOR_Y)
            open_or_focus(self._popouts, key="fir_y", parent=self,
                          title="Morphe FIR — y[n] (FPGA)", draw_fn=draw, size="1000x600")
        elif which == "spec":
            if self.x_sig is None and self.y_sig is None:
                messagebox.showwarning("Atenção", "Nenhum sinal carregado.")
                return
            def draw(fig: Figure):
                fc_plot = (self.ultima_fc_hz if self.ultima_fc_hz is not None
                           else self._ler_fc_opcional())
                _plot_espectro_fir(fig.add_subplot(111), self.x_sig, self.y_sig,
                                   fc_plot, self.var_magdb.get())
            open_or_focus(self._popouts, key="fir_spec", parent=self,
                          title="Morphe FIR — Espectro |X(f)| × |Y(f)|",
                          draw_fn=draw, size="1000x600")

    # ------------------------------------------------------------------
    # Helpers de leitura e bloqueio de botões
    # ------------------------------------------------------------------

    def _set_busy(self, busy: bool):
        st = "disabled" if busy else "normal"
        self.btn_filtrar_sinal.config(state=st)
        self.btn_filtrar_wav.config(state=st)

    def _ler_parametros(self) -> tuple[int, int]:
        modo = _ROTULO_PARA_MODO.get(self.var_modo.get(), FIR_MODO_SW)
        try:
            fc_val = int(round(float(self.var_fc.get().strip().replace(",", "."))))
        except ValueError as e:
            raise ValueError("Frequência de corte fc (Hz) deve ser numérica.") from e
        if fc_val <= 0:
            raise ValueError("Frequência de corte fc (Hz) deve ser > 0.")
        return modo, fc_val

    def _make_fir_client(self):
        client = self.master.tcp_panel.make_client()
        client.timeout = max(float(client.timeout), FIR_MIN_TIMEOUT_S)
        return client

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def _on_gen_x(self, panel: SignalPanel):
        try:
            self.x_sig = panel.build()
            self.y_sig = None
            self.y_ref_sig = None
            self.ultimas_metricas = None
            self.var_resumo_cmp.set("")
            # Se a fc atual for >= fs/2 (ex.: mudou de .wav 44.1 kHz para senoide
            # de 64 Hz), ajusta uma sugestão válida sem surpreender para fs alta.
            if self.x_sig.fs > 2.0:
                fc_cur = self._ler_fc_opcional()
                if fc_cur is None or fc_cur >= 0.5 * self.x_sig.fs:
                    sugestao = max(1, int(round(0.15 * self.x_sig.fs)))
                    self.var_fc.set(str(sugestao))
            self._redraw()
            self.status.set(f"x[n]: {self.x_sig.description}")
        except Exception as e:
            messagebox.showerror("Erro em x[n]", str(e))

    def _on_filtrar_sinal(self):
        if self.x_sig is None:
            messagebox.showwarning("Atenção", "Gere ou carregue x[n] antes.")
            return
        try:
            modo, fc_hz = self._ler_parametros()
            client = self._make_fir_client()
        except Exception as e:
            messagebox.showerror("Configuração", str(e))
            return

        fs_hz = int(round(self.x_sig.fs))
        if fs_hz <= 0:
            messagebox.showerror("Frequência de amostragem",
                                 "O sinal precisa de fs > 0 Hz (ex.: Senóide, .wav ou ADC).")
            return
        if fc_hz >= 0.5 * fs_hz:
            messagebox.showerror(
                "Frequência de corte inválida",
                f"fc = {fc_hz} Hz precisa ser menor que fs/2 = {0.5 * fs_hz:g} Hz.",
            )
            return

        n_amostras = int(self.x_sig.x.size)
        if n_amostras > FIR_SIGNAL_N_MAX:
            messagebox.showerror(
                "Sinal muito longo",
                f"O sinal tem {n_amostras} amostras; o limite do servidor é {FIR_SIGNAL_N_MAX}.",
            )
            return

        x_q = fir_core.para_q1516(self.x_sig.x)
        n0 = int(self.x_sig.n[0]) if self.x_sig.n.size else 0

        self._set_busy(True)
        self.status.set(
            f"Enviando {n_amostras} amostras (fs={fs_hz} Hz, fc={fc_hz} Hz, "
            f"{FIR_MODO_NOMES[modo]}) à FPGA..."
        )

        def worker():
            try:
                req = build_fir_signal_request(x_q, fs_hz=fs_hz, fc_hz=fc_hz, modo=modo)
                resp = client.request(req)
                y_q, modo_efetivo = decode_fir_signal_response(resp)
                y_ref_q = fir_core.fir_referencia_q1516(x_q, modo_efetivo, fc_hz, fs_hz)
                metricas = fir_core.comparar_q1516(y_q, y_ref_q)
                self.after(
                    0,
                    lambda: self._on_sinal_ok(
                        y_q, y_ref_q, modo_efetivo, fc_hz, fs_hz, n0, metricas
                    ),
                )
            except Exception as e:
                self.after(0, lambda err=e: self._on_erro("Erro no filtro FIR", err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_sinal_ok(self, y_q: np.ndarray, y_ref_q: np.ndarray,
                     modo_efetivo: int, fc_hz: int, fs_hz: int,
                     n0: int, metricas: dict):
        nome_modo = FIR_MODO_NOMES.get(modo_efetivo, f"modo {modo_efetivo}")
        n = y_q.size
        idx = np.arange(n, dtype=np.int64) + n0
        self.y_sig = dsp.Signal(
            n=idx,
            x=fir_core.de_q1516(y_q),
            fs=float(fs_hz),
            description=f"{nome_modo}, fc={fc_hz} Hz, {n} amostras (Q15.16)",
        )
        self.y_ref_sig = dsp.Signal(
            n=idx.copy(),
            x=fir_core.de_q1516(y_ref_q),
            fs=float(fs_hz),
            description=f"Referência NumPy Q15.16 ({nome_modo}, fc={fc_hz} Hz)",
        )
        self.ultimo_modo_efetivo = modo_efetivo
        self.ultima_fc_hz = float(fc_hz)
        self.ultimas_metricas = metricas

        self._redraw()
        self._set_busy(False)

        iguais = metricas["iguais"]
        if iguais == n:
            resumo = (
                f"OK: todas as {n} amostras da FPGA são idênticas, BIT A BIT, "
                f"à referência NumPy Q15.16 ({nome_modo}, fc={fc_hz} Hz)."
            )
        else:
            resumo = (
                f"Comparação ({nome_modo}): {iguais}/{n} amostras iguais bit a bit · "
                f"erro máx = {metricas['max_diff_lsb']} LSB "
                f"({metricas['max_diff_float']:.3e}) · RMSE = {metricas['rmse']:.3e}"
            )
        self.var_resumo_cmp.set(resumo)
        self.status.set(resumo)

    def _on_filtrar_wav_placa(self):
        in_path = self.var_path_placa.get().strip()
        if not in_path:
            messagebox.showwarning("Atenção", "Informe o caminho do arquivo .wav na placa.")
            return
        try:
            modo, fc_hz = self._ler_parametros()
            client = self._make_fir_client()
        except Exception as e:
            messagebox.showerror("Configuração", str(e))
            return

        self._set_busy(True)
        self.var_out_placa.set("")
        self.status.set(
            f"Filtrando {in_path} na placa (fc={fc_hz} Hz, {FIR_MODO_NOMES[modo]})..."
        )

        def worker():
            try:
                req = build_fir_wav_request(in_path, fc_hz=fc_hz, modo=modo)
                resp = client.request(req)
                out_path, modo_efetivo = decode_fir_wav_response(resp)
                self.after(0, lambda: self._on_wav_placa_ok(out_path, modo_efetivo, fc_hz))
            except Exception as e:
                self.after(0, lambda err=e: self._on_erro("Erro no FIR (.wav na placa)", err))

        threading.Thread(target=worker, daemon=True).start()

    def _on_wav_placa_ok(self, out_path: str, modo_efetivo: int, fc_hz: int):
        self._set_busy(False)
        nome_modo = FIR_MODO_NOMES.get(modo_efetivo, f"modo {modo_efetivo}")
        msg = f"Salvo na placa: {out_path} ({nome_modo}, fc={fc_hz} Hz)"
        self.var_out_placa.set(msg)
        self.status.set(f"OK — {msg}")
        messagebox.showinfo("FIR concluído na placa", msg)

    def _on_erro(self, titulo: str, err: Exception):
        self._set_busy(False)
        self.status.set("Erro — ver mensagem.")
        messagebox.showerror(titulo, str(err))

    # ------------------------------------------------------------------
    # Exportação (.wav e .mrph)
    # ------------------------------------------------------------------

    def _on_salvar_wav(self):
        if self.y_sig is None:
            messagebox.showwarning("Atenção", "Filtre um sinal via TCP antes de salvar o .wav.")
            return
        path = filedialog.asksaveasfilename(
            title="Salvar áudio filtrado (.wav)",
            defaultextension=".wav",
            initialfile="sinal_filtrado_fpga.wav",
            filetypes=[("Áudio WAV", "*.wav"), ("Todos", "*.*")],
        )
        if not path:
            return
        try:
            fir_core.salvar_wav(path, self.y_sig.x, self.y_sig.fs, formato="float32")
            self.status.set(f"Áudio salvo: {os.path.basename(path)}")
            messagebox.showinfo("OK", f"Áudio filtrado salvo em:\n{path}")
        except Exception as e:
            messagebox.showerror("Erro ao salvar .wav", str(e))

    def _on_abrir_analisador_fir(self):
        FirComparatorWindow(self)

    def _on_salvar_mrph(self):
        if self.x_sig is None:
            messagebox.showwarning("Atenção", "Gere ou carregue x[n] antes de salvar.")
            return
        path = filedialog.asksaveasfilename(
            title="Salvar sinais do FIR em bundle .mrph",
            defaultextension=".mrph",
            initialfile="fir_bundle.mrph",
            filetypes=[("Morphe", "*.mrph"), ("Todos", "*.*")],
        )
        if not path:
            return
        try:
            sections = [
                {
                    "name": "x",
                    "kind": "real",
                    "n":    self.x_sig.n,
                    "data": self.x_sig.x,
                    "description": f"x[n] - {self.x_sig.description}",
                    "fs":   self.x_sig.fs,
                    "dtype_out": "float32",
                },
            ]
            if self.y_sig is not None:
                sections.append({
                    "name": "y",
                    "kind": "real",
                    "n":    self.y_sig.n,
                    "data": self.y_sig.x,
                    "description": f"y[n] FPGA - {self.y_sig.description}",
                    "fs":   self.y_sig.fs,
                    "dtype_out": "float32",
                })
            if self.y_ref_sig is not None:
                sections.append({
                    "name": "y_ref",
                    "kind": "real",
                    "n":    self.y_ref_sig.n,
                    "data": self.y_ref_sig.x,
                    "description": self.y_ref_sig.description,
                    "fs":   self.y_ref_sig.fs,
                    "dtype_out": "float32",
                })
            dsp.save_mrph_bundle(path, title="Morphe FIR", sections=sections)
            self.status.set(f"Bundle salvo: {os.path.basename(path)}")
            messagebox.showinfo(
                "OK",
                f"Bundle salvo em:\n{path}\n\nSeções: {', '.join(s['name'] for s in sections)}",
            )
        except Exception as e:
            messagebox.showerror("Erro ao salvar .mrph", str(e))

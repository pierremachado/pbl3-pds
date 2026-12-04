# Filtragem FIR por Janelamento na DE1-SoC

**TEC513 · Processamento Digital de Sinais · UEFS · Problema 03**

Implementação em hardware reconfigurável (**Verilog / Quartus Prime 20.1 / Cyclone V**) integrada ao processador **HPS (ARM Cortex-A9 / Linux)** e à plataforma **Morphe** de um filtro digital passa-baixas **FIR projetado por janelamento da função seno cardinal**, operando em modo bloco com aritmética de ponto fixo **Q15.16 (32 bits com sinal)** sobre arquivos de áudio `.wav` (32 bits, mono, 44,1 kHz) armazenados em pendrive.

---

## 1. Arquitetura do Sistema

- **Hardware (FPGA — [morphe/Quartus/FIR.v](morphe/Quartus/FIR.v) e [ghrd_top.v](morphe/Quartus/ghrd_top.v)):**
  - Filtro FIR parametrizável com tamanho configurável em tempo de execução (`fir_n_taps`, até 512 taps).
  - Memórias *on-chip* BRAM compartilhadas via ponte **H2F AXI**: `fir_x` (entrada), `fir_h` (coeficientes) e `fir_y` (saída), cada uma com 1024 palavras de 32 bits (4 KiB).
  - Registradores PIO via ponte **Lightweight H2F**: `fir_start`, `fir_done` (handshake em 4 fases), `fir_n_taps` e `fir_sw`.
  - Aritmética **Q15.16 com sinal** (32 bits), multiplicador 32×32 → 64 bits, **acumulador de 80 bits com sinal** (sem risco de overflow interno), reescalonamento `>>> 16` e saturação `saturate_q1516`.
  - Condições de contorno: *zero-padding* nas bordas do bloco na FPGA combinado com **overlap-save** no HPS para sinais longos.
- **Software Embarcado (HPS — [morphe/C/morphe_server.c](morphe/C/morphe_server.c) e [fir_wav.c](morphe/C/fir_wav.c)):**
  - Lê `.wav` (32-bit float ou PCM 16/32-bit, mono) do pendrive montado no Linux do HPS, gera e carrega coeficientes Q15.16 na BRAM `fir_h`, executa a filtragem por blocos na FPGA e grava o `.wav` filtrado de volta no pendrive preservando o cabeçalho RIFF/WAVE válido.
  - Aciona os LEDs de status da placa via `FPGAMGR_GPO` (`hps_0_h2f_gp_gp_out`).
- **Interface e Validação ([morphe/Python/](morphe/Python/) e [octave/validacao_fir.m](octave/validacao_fir.m)):**
  - Janela **Filtro FIR** integrada ao Morphe (`fir_window.py`) para filtragem via TCP (`OP_FIR_SIGNAL`) ou arquivo na placa (`OP_FIR`).
  - **Analisador FIR modular** (`mrph_fir_analyzer.py` + `fir_comparator_window.py`), separado do comparador de FFT (`mrph_fft_analyzer.py`), com validação numérica `FPGA × Q15.16` e `FPGA × float64` no tempo e na frequência, análise de quantização/overflow e exportação em lote.
  - Script de validação independente em **GNU Octave** ([octave/validacao_fir.m](octave/validacao_fir.m)).

---

## 2. Controles na Placa DE1-SoC

### Chaves (`SW[9:7]` — esquerda para a direita) e Displays (`HEX5..HEX0`)

| Chaves | Função | Displays (`HEX5..HEX3` \| `HEX2..HEX1` \| `HEX0`) |
| :--- | :--- | :--- |
| `SW[9] = 0` | Filtro **OFF** (bypass) | `O F F` \| *(apagados)* \| *(apagado)* |
| `SW[9] = 1`, `SW[8:7] = 00` | **ON** — Janela **Retangular** (127 taps) | `O n  ` \| *(apagados)* \| `r` |
| `SW[9] = 1`, `SW[8:7] = 01` | **ON** — Janela **Hamming** (253 taps) | `O n  ` \| *(apagados)* \| `H` |
| `SW[9] = 1`, `SW[8:7] = 10` | **ON** — Janela **Blackman** (379 taps) | `O n  ` \| *(apagados)* \| `b` |
| `SW[9] = 1`, `SW[8:7] = 11` | **ON** — Janela **Hanning** (253 taps) | `O n  ` \| *(apagados)* \| `h` |

### LEDs de Status (`LEDR[9:6]`, vermelhos à esquerda)

| LED | Bit (`gp_out`) | Status |
| :--- | :---: | :--- |
| `LEDR[9]` | bit 0 | **Lendo** (leitura do `.wav` / recepção do sinal) |
| `LEDR[8]` | bit 1 ou `fir_start & ~fir_done` | **Processando** (filtragem em execução na FPGA) |
| `LEDR[7]` | bit 2 | **Gravando** (gravação do `.wav` / envio da saída) |
| `LEDR[6]` | bit 3 | **Erro** (erro de arquivo, parâmetro ou timeout) |

*(Os LEDs `LEDR[3:0]` permanecem reservados à depuração da FFT.)*

---

## 3. Fluxo de Uso com Pendrive na DE1-SoC

No terminal Linux do HPS (SSH ou serial):

```bash
# 1. Identificar e montar o pendrive
lsblk
mkdir -p /mnt/pendrive
mount /dev/sda1 /mnt/pendrive

# 2. Filtrar via Morphe (card "Arquivo .wav na Placa" apontando para /mnt/pendrive/SinalRuidoso.wav)
#    OU diretamente pela linha de comando no HPS (lendo SW[9:7]):
sudo ./fir_wav /mnt/pendrive/SinalRuidoso.wav /mnt/pendrive/saida_filtrada.wav 3350 sw

# 3. Desmontar com segurança antes de retirar o pendrive
umount /mnt/pendrive
```

---

## 4. Resultados de Validação (`SinalRuidoso.wav`, `fs = 44100 Hz`, `fc = 3350 Hz`)

Validação realizada sobre todas as **352.800 amostras** (8,0 s) em [outputs/reports/tabela_comparativa_fir.md](outputs/reports/tabela_comparativa_fir.md):

| Janela | Taps ($N$) | Atraso de grupo | FPGA × Q15.16 | Máx. erro (`float64`) | RMSE (`float64`) | SQNR (dB) | Máx. erro $h[k]$ | Saturações | Atenuação ruído ($\ge 4\text{ kHz}$) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Retangular** | 127 | 63 am. (1,43 ms) | **0 LSB** | `1,637e-3` | `2,281e-5` | **72,55** | `7,628e-6` | 0 | **40,99 dB** |
| **Hamming** | 253 | 126 am. (2,86 ms) | **0 LSB** | `2,019e-3` | `3,320e-5` | **69,17** | `7,617e-6` | 0 | **72,37 dB** |
| **Hanning** | 253 | 126 am. (2,86 ms) | **0 LSB** | `1,932e-3` | `3,248e-5` | **69,36** | `7,476e-6` | 0 | **80,63 dB** |
| **Blackman** | 379 | 189 am. (4,29 ms) | **0 LSB** | `1,980e-3` | `3,719e-5` | **68,20** | `7,585e-6` | 0 | **81,73 dB** |

- **Quantização:** erro máximo dos coeficientes $\le 7{,}63 \times 10^{-6} = \frac{1}{2}\text{LSB}$ ($2^{-17}$).
- **Overflow:** 0 saturações em Q15.16; acumulador de 80 bits usa no pior caso 41/79 bits (38 bits de folga).
- **Síntese Quartus Prime 20.1 (`5CSEMA5F31C6`):** 9.047 ALMs (28%), 1,98 Mbits de BRAM (49%), 12 DSP blocks (14%), `TNS = 0,000` (slack de setup `+6,668 ns` em 50 MHz).

Para reproduzir a validação em GNU Octave:

```bash
octave-cli octave/validacao_fir.m
```

---

## 5. Estrutura do Repositório

- `assets/` — Áudio padrão de entrada (`SinalRuidoso.wav`, 32-bit float, mono, 44,1 kHz).
- `docs/` — Datasheet oficial da placa (`DE1-SoC_User_manual.pdf`).
- `morphe/` — Projeto Quartus/Verilog, servidor C no HPS, aplicativo Python e documentação do Morphe (ver [morphe/README.md](morphe/README.md)).
- `octave/` — Script independente de validação em GNU Octave ([validacao_fir.m](octave/validacao_fir.m)).
- `outputs/` — Áudios filtrados (`wav/`), bundles coletados da FPGA (`mrph/`), capturas da GUI (`png/`), relatórios/tabelas/gráficos em 300 DPI (`reports/`) e validação Octave (`octave/`).

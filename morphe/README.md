# Morphe — ADC, FFT e Filtro FIR

Plataforma para capturar sinais pelo **ADC** de uma placa DE1-SoC, calcular a **FFT** e
executar filtragem **FIR por janelamento** na FPGA da mesma placa, comparando o resultado
do hardware com a referência calculada em software. Baseado no TCC de Carlos Valadão
(UEFS), evoluído no estágio de Antonio Nicassio Santos Lima no LabPS/UEFS, sob supervisão
do Prof. Armando S. Sanca, e estendido com o módulo FIR para o Problema 03 de TEC513 (PDS).
Ver `NOTICE.md` e `LICENSE` (GPL v3).

## Os três blocos de hardware

| bloco | hardware | o que faz |
|---|---|---|
| **ADC** | `Quartus/adc_captura.v` + RAM `adc_buf` | captura o LTC2308 (12 bits, 8 canais, conector J15) a uma fs fixa de 1 kHz a 200 kHz; até 32768 amostras de uma vez, ou contínua em blocos, sem limite |
| **FFT** | `Quartus/fft_wrapper.v` + IP `fft_core` | FFT de 1024 pontos em Q15.8, com ponto flutuante de bloco; sinais maiores viram uma FFT de 1024·M pontos em quatro passos (M FFTs na placa, ligadas no PC) |
| **FIR** | `Quartus/FIR.v` + `controle_painel.v` + RAMs `fir_x`, `fir_h`, `fir_y` | filtro FIR passa-baixas por janelamento em Q15.16 (32 bits com sinal, acumulador de 80 bits), blocos de 1024 amostras via *overlap-save*, até 512 taps, controle por chaves `SW[9:7]`, displays `HEX5..HEX0` e LEDs de status `LEDR[9:6]` |

### Painel físico do FIR na DE1-SoC

- **Chaves (`SW[9:7]`, esquerda → direita):** `SW[9]` liga/desliga o filtro (ON/OFF); `SW[8:7]` seleciona a janela (`00` Retangular 127 taps, `01` Hamming 253 taps, `10` Blackman 379 taps, `11` Hanning 253 taps).
- **Displays de 7 segmentos (`HEX5..HEX0`):** `HEX5..HEX3` exibem `On ` ou `OFF`; `HEX2..HEX1` ficam apagados; `HEX0` exibe `r`, `H`, `b` ou `h` (e apaga em `OFF`).
- **LEDs de status (`LEDR[9:6]`, via `hps_0_h2f_gp_gp_out`):** `LEDR[9]` = Lendo, `LEDR[8]` = Processando, `LEDR[7]` = Gravando, `LEDR[6]` = Erro (`LEDR[3:0]` mantêm o debug da FFT).

### No aplicativo (`Python/morphe_app.py`)

| janela | o que faz |
|---|---|
| **Gerador de Sinais** | gera ou abre de arquivo (`.csv`, `.txt`, `.npy`, `.wav`) um sinal e o salva em `.mrph` |
| **Aquisição (ADC da placa)** | voltímetro, captura única ou contínua, medidas de uma senoide (frequência, SINAD, ENOB), gravação em arquivo |
| **FFT** | manda um sinal gerado, de arquivo ou a última captura do ADC à FFT da placa; magnitude e fase |
| **Filtro FIR** | filtra sinais via TCP (`OP_FIR_SIGNAL`) ou arquivos `.wav` no Linux/pendrive da placa (`OP_FIR`), compara bit a bit em Q15.16 e exporta `.wav` e `.mrph` |
| **Comparador FFT (.mrph)** | abre bundles `.mrph` de FFT (`mrph_fft_analyzer.py` + `comparator_window.py`) e compara FPGA × NumPy (magnitude, real, imaginária) |
| **Analisador FIR (.mrph)** | abre bundles `.mrph` de FIR (`mrph_fir_analyzer.py` + `fir_comparator_window.py`), valida FPGA × Q15.16 e FPGA × `float64` (tempo, espectro, `H(f)`, quantização e overflow), exporta relatórios, 4 gráficos 300 DPI e comparação em lote |

## Usar

Na estação do laboratório, com a placa ligada ao USB-Blaster:

```bash
./morphe-up.sh --board de1soc-02
```

```bash
cd Python && python3 morphe_app.py
```

O `--board` diz qual placa preparar, pelo nome que ela tem no `placas.conf` e no prompt
do console serial (`root@de1soc-02`); a placa 1 é `de1soclinux`, o nome de fábrica. O IP
de hoje vem sozinho da rede. **Não deixe o `--board` de fora:** desde 22/10/2026 o
`placas.conf` não diz qual cabo é de qual placa, e sem ele o script só consegue
*deduzir* a placa — pergunta se é aquela mesma e, com mais de uma placa na rede ou sem
terminal, para pedindo o `--board`.

No HPS, também está disponível o utilitário de linha de comando `C/fir_wav` para filtrar
um `.wav` diretamente no Linux da placa (por exemplo, a partir de um pendrive montado):

```bash
sudo ./fir_wav /mnt/pendrive/SinalRuidoso.wav /mnt/pendrive/saida_filtrada.wav 3350 sw
```

O passo a passo completo de preparação da placa e da estação está em `PREPARACAO.md`.

## O que é cada pasta

| pasta | o que é |
|---|---|
| `Python/` | aplicativo (`morphe_app.py`), janelas (`fft_window.py`, `fir_window.py`, `comparator_window.py`, `fir_comparator_window.py`, `aquisicao_window.py`, `signal_generator_window.py`) e módulos puros (`dsp_core.py`, `fir_core.py`, `mrph_fft_analyzer.py`, `mrph_fir_analyzer.py`, `morphe_protocol.py`, `blocos.py`) |
| `C/` | servidor TCP no ARM da placa (`morphe_server.c`, com `OP_FIR=10` e `OP_FIR_SIGNAL=11`), utilitário CLI (`fir_wav.c`), cabeçalhos (`hps_0.h`, `morphe_protocol.h`, `morphe_config.h`) e `autostart/` |
| `Quartus/` | projeto Quartus/Qsys da FPGA (`FIR.v`, `controle_painel.v`, `ghrd_top.v`, `fft_wrapper.v`, `adc_captura.v`, `soc_system.qsys`) e bitstream em `output_files/` |
| `Python/ferramentas/` | testes contra a placa: `testa_adc.py`, `testa_blocos.py`, `testa_porta_estado.py`, `estado_placas.py` |
| `exemplos/` | bundle `.mrph` de FFT e sinais de teste em `exemplos/sinais/` |
| `docs/` | documentação técnica (abaixo) |
| raiz | `morphe-up.sh`, `deploy.sh`, `instala-quartus.sh`, `instala-morphe.sh`, `atualizar.sh`, `atualizar-lab.sh`, `placas.conf` |

## Documentação

| arquivo | assunto |
|---|---|
| `docs/como-funciona/como-funciona.pdf` | como a plataforma funciona por dentro (FPGA, servidor, protocolo, aplicativo, infraestrutura) e o que mexer para acrescentar um módulo |
| `PREPARACAO.md` | preparar a placa, instalar para uma turma, Quartus nos computadores |
| `docs/ADC.md` | o ADC da placa: pinagem do J15, faixas, captura, medidas |
| `docs/PRECISAO-NUMERICA.md` | formato Q15.8 da FFT, normalização e ENOB do ADC |
| `docs/COMPILAR.md` | como gerar o bitstream a partir do repositório e mapa de endereços |
| `docs/NOVA-PLACA.md` | incorporar uma placa nova ao laboratório |
| `docs/de1-soc/` | manuais da placa e folha de dados do LTC2308 |

## Estado

Os três blocos (ADC, FFT e FIR com controle de painel e LEDs de status) estão integrados
em hardware (`Quartus/output_files/soc_system_time_limited.sof`, compilado sem violações
de timing no Quartus Prime 20.1), no servidor C (`C/morphe_server.c` e `C/fir_wav.c`) e no
aplicativo Python (`Python/morphe_app.py`), com validação numérica completa na DE1-SoC.

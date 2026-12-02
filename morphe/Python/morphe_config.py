"""morphe_config.py -- limites e tamanhos do hardware Morphe.

Espelho do morphe_config.h em C. Centraliza limites e tamanhos do
hardware da FPGA Morphe (DE1-SoC) para que cliente Python e servidor C
permanecam sincronizados.

Mude APENAS este arquivo (e morphe_config.h em C, em paralelo) ao
reconfigurar o hardware -- o restante do codigo importa daqui.
"""
from __future__ import annotations

# ---- FFT -----------------------------------------------------------------

#: Tamanho fixo da FFT no hardware (Buffered Burst). Deve ser potencia de 2.
FFT_N: int = 1024

#: Largura util dos dados nas SRAMs da FFT, em bits (com sinal).
#: Os 24 bits baixos sao usados pela FPGA (num[23:0] em Verilog); os 8 bits
#: altos sao sign-extension para que o transporte int32 entre cliente
#: Python e servidor C carregue valor matematicamente correto.
FFT_DATA_BITS: int = 24

#: Bits fracionarios do formato Q15.8 (1 sinal + 15 inteiros + 8 fracionarios).
#: Fator de escala: valor_int24 = round(valor_float * 2^FFT_FRAC_BITS).
#: Faixa: [-32768.0, +32767.99609375]; resolucao: 2^-8 = 0.00390625.
FFT_FRAC_BITS: int = 8

# ---- ADC (LTC2308, captura a fs fixa pelo adc_captura.v) ------------------
# Amostras por captura: a RAM adc_buf tem 2^15 palavras.
ADC_N_MAX: int = 32768
# fs = ADC_CLK_HZ / divisor, divisor em [ADC_DIV_MIN, ADC_DIV_MAX]:
# de 1 kHz a 200 kHz. So valem as fs em que 50 MHz / fs e inteiro.
ADC_CLK_HZ: int = 50_000_000
ADC_DIV_MIN: int = 250
ADC_DIV_MAX: int = 50_000
# Um passo do conversor: referencia de 4,096 V em 12 bits = 1 mV, nos dois
# modos (unipolar 0..4,095 V; bipolar -2,048..+2,047 V).
ADC_LSB_V: float = 4.096 / 4096

# ---- FIR (filtro passa-baixas por janelamento em Q15.16, FIR.v) ----------
# Espelho de MORPHE_FIR_* do morphe_config.h.
FIR_N_SAMPLES: int = 1024
FIR_N_TAPS_MAX: int = 512
FIR_PATH_MAX: int = 512
FIR_SIGNAL_N_MAX: int = 4_000_000
FIR_FC_DEFAULT_HZ: int = 3725

# ---- Rede ----------------------------------------------------------------

#: Porta TCP padrao do servidor (cliente pode sobrescrever).
DEFAULT_PORT: int = 5000


# ---- Sanidade ------------------------------------------------------------
# Estas asserts pegam configuracoes inconsistentes na hora do import.

assert FFT_N > 0 and (FFT_N & (FFT_N - 1)) == 0, \
    "FFT_N deve ser potencia de 2"
assert FFT_DATA_BITS in (8, 16, 24, 32), \
    "FFT_DATA_BITS suportados: 8, 16, 24, 32"
assert 0 <= FFT_FRAC_BITS < FFT_DATA_BITS, \
    "FFT_FRAC_BITS deve ser >= 0 e < FFT_DATA_BITS"

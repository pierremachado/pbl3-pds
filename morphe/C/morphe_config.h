/*
 * morphe_config.h -- limites e tamanhos do hardware Morphe (DE1-SoC).
 *
 * PONTO UNICO DE CONFIGURACAO. Espelhe qualquer mudanca aqui no
 * morphe_config.py do cliente Python para manter os dois lados
 * sincronizados.
 *
 * Esses valores refletem o tamanho REAL configurado no Qsys/Quartus:
 *
 *   - FFT IP core (Buffered Burst, N=1024 pontos)
 *     SRAMs xn_re, xn_imag, yn_re, yn_imag dimensionadas para
 *     MORPHE_FFT_N entradas de int32_t cada (= 4 KiB cada).
 *
 *     Hardware: cada palavra usa 24 bits uteis (Q15.8 com sinal,
 *     num[23:0] no Verilog). Os 8 bits altos sao sign-extension do
 *     bit 23 -- usados apenas para que leituras int32_t pelo HPS
 *     deem o valor decimal correto. O IP da FFT ignora bits[31:24].
 *
 *     Software: tudo e tratado como int32_t (com sinal). O cliente
 *     Python codifica/decodifica Q15.8 transparentemente antes de
 *     enviar pelo protocolo Morphe.
 *
 *   - ADC LTC2308: captura a fs fixa na RAM adc_buf (adc_captura.v).
 *
 * Se voce alterar qualquer numero abaixo, REGENERE hps_0.h a partir
 * do Qsys -- e atualize o morphe_config.py em sequencia.
 */
#ifndef MORPHE_CONFIG_H
#define MORPHE_CONFIG_H

/* ---- FFT --------------------------------------------------------------- */

/* Tamanho fixo da FFT no hardware (Buffered Burst). Deve ser potencia de 2. */
#define MORPHE_FFT_N            1024

/* Largura das amostras da FFT em bits, do ponto de vista do software
 * (C/Python e do protocolo de fio). Cada amostra ocupa um int32_t
 * com sinal -- 4 bytes por valor real, 4 bytes por valor imaginario.
 *
 * No hardware apenas os 24 bits baixos sao usados (formato Q15.8); os
 * 8 bits altos sao sign-extension do bit 23. A reducao para 24 bits
 * e responsabilidade da camada de codificacao no cliente Python. */
#define MORPHE_FFT_DATA_BITS    32

/* Numero de bits fracionarios do formato Q15.8 usado nas SRAMs da FFT.
 * O cliente Python codifica cada amostra real em Q15.8 (1 bit sinal +
 * 15 int + 8 frac = 24 bits uteis em int32_t com sign-extension) antes
 * de enviar. O servidor desfaz essa pre-escala dividindo a saida da
 * FFT por 2^MORPHE_FFT_FRAC_BITS = 256, alem de aplicar o fator BFP. */
#define MORPHE_FFT_FRAC_BITS    8

/* ---- ADC (LTC2308, captura a fs fixa pelo adc_captura.v) --------------- */

/* Amostras por captura: a RAM adc_buf tem 2^15 palavras de 32 bits
 * (ADDR_BITS do Verilog). */
#define MORPHE_ADC_N_MAX        32768

/* fs = MORPHE_ADC_CLK_HZ / divisor. O divisor minimo e o DIV_MIN do
 * Verilog (200 kHz); o maximo so limita a duracao (1 kHz: 32768 amostras
 * levam 33 s, e o servidor fica ocupado esse tempo todo). */
#define MORPHE_ADC_CLK_HZ       50000000
#define MORPHE_ADC_DIV_MIN      250
#define MORPHE_ADC_DIV_MAX      50000

/* Palavra de configuracao do LTC2308 (6 bits: S/D O/S S1 S0 UNI SLP). */
#define MORPHE_ADC_CFG_UNI      0x02U   /* 1 = unipolar, 0 = bipolar (compl. de 2) */
#define MORPHE_ADC_CFG_SLP      0x01U   /* sleep: recusado, a referencia leva 200 ms */
/* Bit 6 do PIO adc_config (fora da palavra do LTC2308): captura continua, com a
 * RAM como buffer circular. Quem o liga e o servidor, no OP_ADC_CONTINUO. */
#define MORPHE_ADC_CFG_CONTINUO 0x40U

/* ---- Rede -------------------------------------------------------------- */

/* Porta TCP padrao do servidor (cliente pode sobrescrever). */
#define MORPHE_DEFAULT_PORT     5000

/* ---- FIR (filtro passa-baixas por janelamento em Q15.16) ---------------- */

/* O hardware FIR.v processa blocos de 1024 amostras com ate 512 taps em
 * formato Q15.16. Para sinais maiores que 1024 amostras, o servidor divide
 * em blocos via overlap-save. */
#define MORPHE_FIR_N_SAMPLES    1024
#define MORPHE_FIR_N_TAPS_MAX   512
#define MORPHE_FIR_PATH_MAX     512
#define MORPHE_FIR_SIGNAL_N_MAX 4000000 /* ~4M amostras (~16 MB, ~90s a 44.1 kHz) */
#define MORPHE_FIR_FC_DEFAULT   3725U   /* fc padrao (Hz) quando n_h == 0 */

#endif /* MORPHE_CONFIG_H */

/*
 * morphe_protocol.h -- constantes e layouts do protocolo Morphe-TCP.
 *
 * Este arquivo e o espelho em C do morphe_protocol.py do host.
 * Tudo em network byte order (big-endian).
 *
 * Os limites/tamanhos do hardware ficam em morphe_config.h (incluido
 * abaixo). Aqui estao apenas as definicoes do protocolo de fio.
 *
 * Request header (20 bytes):
 *   uint32 magic    = 0x4D52504D ('MRPM')
 *   uint16 version  = 1
 *   uint16 opcode   (2=FFT, 3=PING, 7=ADC, 8=ADC_CONTINUO, 10=FIR,
 *                    11=FIR_SIGNAL; os numeros que faltam eram de blocos
 *                    que esta versao nao tem)
 *   uint16 dtype    (1=int32, 2=float32)
 *   uint16 flags    (0; no ADC, config do LTC2308; no FIR, modo/janela)
 *   uint32 n_x      (comprimento de x; no ADC, amostras; no FIR, len(path))
 *   uint32 n_h      (0 na FFT; no ADC, divisor; no FIR/FIR_SIGNAL, fc_hz)
 *
 * Payload do request, por opcode:
 *   FFT      -> n_x amostras REAIS   (int32 Q15.8), 4 bytes cada
 *   ADC      -> sem payload. n_x = numero de amostras, n_h = divisor
 *               (fs = 50 MHz / n_h), flags = palavra de configuracao do
 *               LTC2308 (6 bits: S/D O/S S1 S0 UNI SLP). A resposta traz
 *               n_x codigos int32 do conversor: 0..4095 em modo unipolar,
 *               -2048..2047 em bipolar (1 LSB = 1 mV); extra = divisor.
 *   ADC_CONTINUO -> igual ao ADC, mas n_x = total de amostras sem o limite
 *               da RAM (0 = ate o cliente parar). A resposta e diferente:
 *               o cabecalho (status OK, n_out = 0, extra = divisor) e depois
 *               uma sequencia de BLOCOS, enquanto a captura segue:
 *                   uint32 n       amostras neste bloco
 *                   uint32 estado  0 = segue; 1 = fim; 2 = perdeu amostras
 *                                  (o servidor nao acompanhou); 3 = timeout
 *                   n x int32      codigos, como no ADC
 *               O ultimo bloco tem n = 0 e estado != 0. Os blocos sao
 *               continuos no tempo; com estado 2, o que veio antes vale.
 *               Para parar antes, o cliente manda 1 byte qualquer (ou fecha
 *               a conexao).
 *   FIR      -> n_x bytes UTF-8 com o caminho do .wav na placa; n_h = fc_hz
 *               (0 = padrao); flags = modo (0=SW[2:0], 1=Retangular,
 *               2=Hamming, 3=Blackman, 4=Hanning, 5=Bypass). A resposta traz
 *               n_out bytes UTF-8 com o caminho do .wav filtrado salvo na
 *               placa; extra = modo efetivamente aplicado (1..5).
 *   FIR_SIGNAL -> 4 bytes uint32 big-endian com fs_hz, seguidos de n_x
 *               amostras int32 Q15.16 big-endian; n_h = fc_hz (0 = padrao);
 *               flags = modo (0..5, como no FIR). A resposta traz n_x
 *               amostras int32 Q15.16 filtradas pela FPGA (overlap-save);
 *               extra = modo efetivamente aplicado (1..5).
 *
 * Response header (20 bytes):
 *   uint32 magic    = 0x4D52504E ('MRPN')
 *   uint16 version  = 1
 *   uint16 opcode   (espelha o request)
 *   uint16 dtype    (dtype do payload de saida)
 *   uint16 status   (0 = OK)
 *   uint32 n_out    (no. de amostras; para erro/PING/FIR: bytes do texto)
 *   uint32 extra    (0; no ADC, divisor usado; no FIR/FIR_SIGNAL, modo 1..5)
 */
#ifndef MORPHE_PROTOCOL_H
#define MORPHE_PROTOCOL_H

#include <stdint.h>

#include "morphe_config.h"   /* tamanhos/limites do hardware */

#define MORPHE_MAGIC_REQ   0x4D52504DU   /* 'MRPM' */
#define MORPHE_MAGIC_RESP  0x4D52504EU   /* 'MRPN' */
#define MORPHE_VERSION     1U

#define MORPHE_OP_FFT      2U
#define MORPHE_OP_PING     3U   /* descoberta de servico */
#define MORPHE_OP_ADC      7U   /* captura do LTC2308 a fs fixa (adc_captura.v) */
#define MORPHE_OP_ADC_CONTINUO 8U   /* a mesma, sem limite de tamanho, em blocos */

#define MORPHE_OP_FIR          10U  /* filtro FIR em blocos sobre .wav na placa */
#define MORPHE_OP_FIR_SIGNAL   11U  /* filtro FIR em blocos sobre sinal Q15.16 via TCP */

/* Modos do FIR enviados no campo flags do cabecalho */
#define MORPHE_FIR_MODO_SW     0U   /* le SW[2:0] da placa (on/off e janela) */
#define MORPHE_FIR_MODO_RET    1U   /* Retangular (127 taps) */
#define MORPHE_FIR_MODO_HAMM   2U   /* Hamming (253 taps) */
#define MORPHE_FIR_MODO_BLACK  3U   /* Blackman (379 taps) */
#define MORPHE_FIR_MODO_HANN   4U   /* Hanning (253 taps) */
#define MORPHE_FIR_MODO_OFF    5U   /* Bypass (copia o audio sem filtrar) */

/* Estado de cada bloco da resposta do ADC_CONTINUO. */
#define MORPHE_ADC_BLOCO_SEGUE    0U
#define MORPHE_ADC_BLOCO_FIM      1U
#define MORPHE_ADC_BLOCO_PERDEU   2U
#define MORPHE_ADC_BLOCO_TIMEOUT  3U

#define MORPHE_DTYPE_INT32    1U
#define MORPHE_DTYPE_FLOAT32  2U

#define MORPHE_STATUS_OK              0U
#define MORPHE_STATUS_BAD_MAGIC       1U
#define MORPHE_STATUS_BAD_VERSION     2U
#define MORPHE_STATUS_BAD_OPCODE      3U
#define MORPHE_STATUS_BAD_DTYPE       4U
#define MORPHE_STATUS_BAD_SIZE        5U
#define MORPHE_STATUS_FPGA_TIMEOUT    6U
#define MORPHE_STATUS_INTERNAL_ERROR  7U
/* A FPGA ainda esta com o bitstream de fabrica (placa recem-ligada); o
 * morphe-up.sh ainda nao programou o do Morphe nesta placa. */
#define MORPHE_STATUS_FPGA_NAO_PREPARADA 8U

#define MORPHE_HEADER_SIZE 20

#endif /* MORPHE_PROTOCOL_H */

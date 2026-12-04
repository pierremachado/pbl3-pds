#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>
#include "hps_0.h"

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#define LW_BASE      0xFF200000U
#define LW_SPAN      0x00005000U
#define H2F_BASE     0xC0000000U
#define H2F_SPAN     0x00050000U
#define FPGAMGR_BASE 0xFF706000U
#define FPGAMGR_SPAN 0x00001000U
#define FPGAMGR_GPO  0x10U
#define FIR_LED_OFF      0x0U
#define FIR_LED_LENDO    (1U << 0) /* LEDR[9] */
#define FIR_LED_PROC     (1U << 1) /* LEDR[8] */
#define FIR_LED_GRAVANDO (1U << 2) /* LEDR[7] */
#define FIR_LED_ERRO     (1U << 3) /* LEDR[6] */
#define N_SAMPLES 1024

typedef struct {
    uint16_t audio_format;
    uint16_t num_channels;
    uint32_t sample_rate;
    uint16_t bits_per_sample;
    uint32_t num_frames;
    double  *samples; /* mono normalizado [-1.0, 1.0] */
} WavData;

static int32_t double_to_q1516(double v) {
    double scaled = llround(v * 65536.0);
    if (scaled >  2147483647.0) return  2147483647;
    if (scaled < -2147483648.0) return -2147483648;
    return (int32_t)scaled;
}

static int read_wav(const char *path, WavData *w) {
    FILE *f = fopen(path, "rb");
    if (!f) { perror("Erro ao abrir WAV"); return -1; }

    char riff[4], wave[4];
    uint32_t riff_size;
    if (fread(riff, 1, 4, f) != 4 || fread(&riff_size, 4, 1, f) != 1 ||
        fread(wave, 1, 4, f) != 4 || memcmp(riff, "RIFF", 4) || memcmp(wave, "WAVE", 4)) {
        fprintf(stderr, "Arquivo nao e WAV RIFF valido.\n");
        fclose(f); return -1;
    }

    memset(w, 0, sizeof(*w));
    int found_fmt = 0, found_data = 0;
    uint32_t data_size = 0;
    long data_offset = 0;

    while (!found_data) {
        char id[4];
        uint32_t sz;
        if (fread(id, 1, 4, f) != 4 || fread(&sz, 4, 1, f) != 1) break;
        if (memcmp(id, "fmt ", 4) == 0) {
            uint32_t byte_rate;
            uint16_t block_align;
            fread(&w->audio_format, 2, 1, f);
            fread(&w->num_channels, 2, 1, f);
            fread(&w->sample_rate,  4, 1, f);
            fread(&byte_rate,       4, 1, f);
            fread(&block_align,     2, 1, f);
            fread(&w->bits_per_sample, 2, 1, f);
            if (sz > 16) fseek(f, sz - 16, SEEK_CUR);
            found_fmt = 1;
        } else if (memcmp(id, "data", 4) == 0) {
            data_size = sz;
            data_offset = ftell(f);
            found_data = 1;
        } else {
            fseek(f, sz + (sz & 1), SEEK_CUR);
        }
    }

    if (!found_fmt || !found_data) {
        fprintf(stderr, "Chunks fmt/data nao encontrados.\n");
        fclose(f); return -1;
    }

    uint32_t bytes_per_sample = w->bits_per_sample / 8;
    uint32_t frame_bytes = bytes_per_sample * w->num_channels;
    w->num_frames = data_size / frame_bytes;
    w->samples = (double *)malloc(w->num_frames * sizeof(double));
    if (!w->samples) { fclose(f); return -1; }

    fseek(f, data_offset, SEEK_SET);
    for (uint32_t i = 0; i < w->num_frames; i++) {
        double val = 0.0;
        if (w->audio_format == 1 && w->bits_per_sample == 16) {
            int16_t s = 0;
            fread(&s, 2, 1, f);
            val = (double)s / 32768.0;
        } else if (w->audio_format == 1 && w->bits_per_sample == 32) {
            int32_t s = 0;
            fread(&s, 4, 1, f);
            val = (double)s / 2147483648.0;
        } else if (w->audio_format == 3 && w->bits_per_sample == 32) {
            float s = 0.0f;
            fread(&s, 4, 1, f);
            val = (double)s;
        } else {
            fprintf(stderr, "Formato nao suportado: fmt=%u bps=%u\n",
                    w->audio_format, w->bits_per_sample);
            free(w->samples); fclose(f); return -1;
        }
        if (w->num_channels > 1)
            fseek(f, (w->num_channels - 1) * bytes_per_sample, SEEK_CUR);
        w->samples[i] = val;
    }

    fclose(f);
    return 0;
}

static int write_wav_mono(const char *path, const WavData *ref, const double *y) {
    FILE *f = fopen(path, "wb");
    if (!f) { perror("Erro ao criar WAV de saida"); return -1; }

    uint16_t fmt = ref->audio_format;
    uint16_t ch = 1;
    uint16_t bps = ref->bits_per_sample;
    uint16_t block_align = ch * (bps / 8);
    uint32_t byte_rate = ref->sample_rate * block_align;
    uint32_t data_size = ref->num_frames * block_align;
    uint32_t riff_size = 36 + data_size;
    uint32_t fmt_size = 16;

    fwrite("RIFF", 1, 4, f); fwrite(&riff_size, 4, 1, f);
    fwrite("WAVE", 1, 4, f);
    fwrite("fmt ", 1, 4, f); fwrite(&fmt_size, 4, 1, f);
    fwrite(&fmt, 2, 1, f);   fwrite(&ch, 2, 1, f);
    fwrite(&ref->sample_rate, 4, 1, f);
    fwrite(&byte_rate, 4, 1, f);
    fwrite(&block_align, 2, 1, f);
    fwrite(&bps, 2, 1, f);
    fwrite("data", 1, 4, f); fwrite(&data_size, 4, 1, f);

    for (uint32_t i = 0; i < ref->num_frames; i++) {
        double v = y[i];
        if (v >  1.0) v =  1.0;
        if (v < -1.0) v = -1.0;
        if (fmt == 1 && bps == 16) {
            int16_t s = (int16_t)llround(v * 32767.0);
            fwrite(&s, 2, 1, f);
        } else if (fmt == 1 && bps == 32) {
            int32_t s = (int32_t)llround(v * 2147483647.0);
            fwrite(&s, 4, 1, f);
        } else if (fmt == 3 && bps == 32) {
            float s = (float)v;
            fwrite(&s, 4, 1, f);
        }
    }

    fclose(f);
    return 0;
}

/* tipo: 0=Retangular(127), 1=Hamming(253), 2=Blackman(379), 3=Hanning(253) */
static int gerar_coeficientes(int tipo, double fc, double fs, int32_t *h_q15) {
    int N = (tipo == 0) ? 127 : (tipo == 2) ? 379 : 253;
    double h[512];
    double wc = 2.0 * M_PI * fc / fs;
    double alpha = (N - 1) / 2.0;
    double soma = 0.0;

    for (int n = 0; n < N; n++) {
        double m = n - alpha;
        double hd = (fabs(m) < 1e-12) ? (wc / M_PI) : (sin(wc * m) / (M_PI * m));
        double w = 1.0;
        if (tipo == 1)      w = 0.54 - 0.46 * cos(2.0 * M_PI * n / (N - 1));
        else if (tipo == 2) w = 0.42 - 0.50 * cos(2.0 * M_PI * n / (N - 1))
                                     + 0.08 * cos(4.0 * M_PI * n / (N - 1));
        else if (tipo == 3) w = 0.50 - 0.50 * cos(2.0 * M_PI * n / (N - 1));
        h[n] = hd * w;
        soma += h[n];
    }

    for (int n = 0; n < N; n++) {
        h_q15[n] = double_to_q1516(h[n] / soma);
    }
    return N;
}

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "Uso: %s entrada.wav saida.wav [fc_hz] [sw|ret|hamm|black|hann|off]\n", argv[0]);
        return 1;
    }

    const char *in_path  = argv[1];
    const char *out_path = argv[2];
    double fc = (argc >= 4) ? atof(argv[3]) : 3350.0;
    const char *modo = (argc >= 5) ? argv[4] : "sw";

    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) { perror("open /dev/mem"); return 1; }

    void *lw_map  = mmap(NULL, LW_SPAN,  PROT_READ | PROT_WRITE, MAP_SHARED, fd, LW_BASE);
    void *h2f_map = mmap(NULL, H2F_SPAN, PROT_READ | PROT_WRITE, MAP_SHARED, fd, H2F_BASE);
    void *mgr_map = mmap(NULL, FPGAMGR_SPAN, PROT_READ | PROT_WRITE, MAP_SHARED, fd, FPGAMGR_BASE);
    if (lw_map == MAP_FAILED || h2f_map == MAP_FAILED) {
        perror("mmap"); close(fd); return 1;
    }
    volatile uint32_t *fpgamgr_gpo = (mgr_map != MAP_FAILED)
        ? (volatile uint32_t *)((char *)mgr_map + FPGAMGR_GPO) : NULL;
    #define SET_LEDS(m) do { if (fpgamgr_gpo) *fpgamgr_gpo = (m); } while (0)

    SET_LEDS(FIR_LED_LENDO);
    WavData wav;
    if (read_wav(in_path, &wav) != 0) {
        SET_LEDS(FIR_LED_ERRO);
        return 1;
    }
    printf("WAV: %u Hz | %u bits (fmt=%u) | %u canais | %u amostras\n",
           wav.sample_rate, wav.bits_per_sample, wav.audio_format,
           wav.num_channels, wav.num_frames);

    volatile uint32_t *fir_start  = (volatile uint32_t *)((char *)lw_map  + FIR_START_BASE);
    volatile uint32_t *fir_done   = (volatile uint32_t *)((char *)lw_map  + FIR_DONE_BASE);
    volatile uint32_t *fir_ntaps  = (volatile uint32_t *)((char *)lw_map  + FIR_N_TAPS_BASE);
    volatile uint32_t *fir_sw     = (volatile uint32_t *)((char *)lw_map  + FIR_SW_BASE);

    volatile uint32_t *fir_x = (volatile uint32_t *)((char *)h2f_map + FIR_X_BASE);
    volatile uint32_t *fir_h = (volatile uint32_t *)((char *)h2f_map + FIR_H_BASE);
    volatile uint32_t *fir_y = (volatile uint32_t *)((char *)h2f_map + FIR_Y_BASE);

    int ativo = 1;
    int tipo  = 1; /* padrao Hamming */

    if (strcmp(modo, "sw") == 0) {
        uint32_t sw = *fir_sw & 0x7U;
        ativo = (sw & 1U) ? 1 : 0;
        tipo  = (int)((sw >> 1) & 0x3U); /* 00:ret, 01:hamm, 10:black, 11:hann */
        printf("Switches SW[9:7] = 0x%X -> %s\n", sw, ativo ? "ON" : "OFF (bypass)");
    } else if (strcmp(modo, "off")   == 0) { ativo = 0; }
      else if (strcmp(modo, "ret")   == 0) { tipo = 0; }
      else if (strcmp(modo, "hamm")  == 0) { tipo = 1; }
      else if (strcmp(modo, "black") == 0) { tipo = 2; }
      else if (strcmp(modo, "hann")  == 0) { tipo = 3; }

    double *y_out = (double *)malloc(wav.num_frames * sizeof(double));
    if (!y_out) { SET_LEDS(FIR_LED_ERRO); return 1; }

    SET_LEDS(FIR_LED_PROC);

    if (!ativo) {
        memcpy(y_out, wav.samples, wav.num_frames * sizeof(double));
        printf("Filtro desligado (bypass): copiando audio original.\n");
    } else {
        const char *nomes[] = {"Retangular", "Hamming", "Blackman", "Hanning"};
        int32_t h_q15[512];
        int n_taps = gerar_coeficientes(tipo, fc, (double)wav.sample_rate, h_q15);
        printf("Filtrando na FPGA: %s | N=%d taps | fc=%.1f Hz\n", nomes[tipo], n_taps, fc);

        /* Carrega coeficientes e configura N_TAPS */
        *fir_start = 0;
        *fir_ntaps = (uint32_t)n_taps;
        for (int k = 0; k < n_taps; k++) fir_h[k] = (uint32_t)h_q15[k];

        int32_t *x_q15 = (int32_t *)malloc(wav.num_frames * sizeof(int32_t));
        for (uint32_t i = 0; i < wav.num_frames; i++)
            x_q15[i] = double_to_q1516(wav.samples[i]);

        int overlap = n_taps - 1;
        int step    = N_SAMPLES - overlap;
        uint32_t blocos = 0;

        for (uint32_t pos = 0; pos < wav.num_frames; pos += (uint32_t)step) {
            for (int i = 0; i < N_SAMPLES; i++) {
                int64_t idx = (int64_t)pos - overlap + i;
                int32_t s = (idx >= 0 && idx < (int64_t)wav.num_frames) ? x_q15[idx] : 0;
                fir_x[i] = (uint32_t)s;
            }

            *fir_start = 1;
            uint32_t t = 0;
            while ((*fir_done & 1U) == 0U) {
                if (++t > 50000000U) { SET_LEDS(FIR_LED_ERRO); fprintf(stderr, "Timeout esperando fir_done=1!\n"); return 2; }
            }

            uint32_t count = (wav.num_frames - pos < (uint32_t)step) ? (wav.num_frames - pos) : (uint32_t)step;
            for (uint32_t j = 0; j < count; j++) {
                int32_t yq = (int32_t)fir_y[overlap + j];
                y_out[pos + j] = (double)yq / 65536.0;
            }

            *fir_start = 0;
            t = 0;
            while ((*fir_done & 1U) != 0U) {
                if (++t > 50000000U) { SET_LEDS(FIR_LED_ERRO); fprintf(stderr, "Timeout esperando fir_done=0!\n"); return 2; }
            }
            blocos++;
        }

        free(x_q15);
        printf("Concluido! %u blocos de 1024 amostras processados na FPGA.\n", blocos);
    }

    SET_LEDS(FIR_LED_GRAVANDO);
    int rc_write = write_wav_mono(out_path, &wav, y_out);
    if (rc_write == 0) {
        printf("Arquivo salvo: %s\n", out_path);
        SET_LEDS(FIR_LED_OFF);
    } else {
        SET_LEDS(FIR_LED_ERRO);
    }

    free(y_out);
    free(wav.samples);
    if (mgr_map != MAP_FAILED) munmap(mgr_map, FPGAMGR_SPAN);
    munmap(lw_map, LW_SPAN);
    munmap(h2f_map, H2F_SPAN);
    close(fd);
    return (rc_write == 0) ? 0 : 1;
}

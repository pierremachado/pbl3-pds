/*
 * morphe_server.c — servidor TCP no HPS da DE1-SoC.
 *
 * Recebe requests do host (Python) via protocolo Morphe, executa a operação
 * na FPGA (captura do ADC ou FFT) acessando SRAMs/PIOs mapeados em /dev/mem, e
 * devolve o resultado pelo mesmo socket.
 *
 * Compilar: make
 * Rodar:    sudo ./morphe_server [porta]
 *
 * Requer root (mmap /dev/mem). Single-threaded — atende uma conexão por vez.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <fcntl.h>
#include <time.h>
#include <math.h>
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

#include <dirent.h>

#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/types.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <arpa/inet.h>
#include <signal.h>
#include <pthread.h>
#include <ifaddrs.h>
#include <net/if.h>

#include "morphe_protocol.h"
#include "hps_0.h"
#include "address_map_arm.h"

#define ENABLE_DEBUG_FILES 1

/* Quantos bundles .mrph de depuracao manter por tipo de operacao. Antes nao
 * havia limite: cada operacao gravava um arquivo e nenhum era apagado, o que
 * enche o cartao SD de uma placa de laboratorio em silencio -- e cartao cheio
 * nao falha na hora, falha na proxima gravacao, longe da causa. Ajustavel em
 * tempo de execucao pela variavel de ambiente MORPHE_DUMP_MAX; 0 desliga. */
#define MORPHE_DUMP_MAX_PADRAO 100

/* =======================================================================
 * Mmap da regiao FPGA on-chip -- tamanho derivado automaticamente do
 * hps_0.h. NAO ajustar a mao.
 * ======================================================================= */

#define _MORPHE_MAX2(a, b)              ((a) > (b) ? (a) : (b))
#define _MORPHE_MAX3(a, b, c)           _MORPHE_MAX2(_MORPHE_MAX2(a, b), c)
#define _MORPHE_MAX4(a, b, c, d)        _MORPHE_MAX2(_MORPHE_MAX2(a, b), _MORPHE_MAX2(c, d))

#define _MORPHE_END(BASE, SPAN)         ((BASE) + (SPAN))
#define _MORPHE_PAGE_SIZE               0x1000U      /* 4 KiB */
#define _MORPHE_ROUND_UP(x, m)          (((x) + (m) - 1U) & ~((m) - 1U))

#define _MORPHE_END_FFT \
    _MORPHE_MAX4( \
        _MORPHE_END(FFT_XN_RE_BASE,   FFT_XN_RE_SPAN), \
        _MORPHE_END(FFT_XN_IMAG_BASE, FFT_XN_IMAG_SPAN), \
        _MORPHE_END(FFT_YN_RE_BASE,   FFT_YN_RE_SPAN), \
        _MORPHE_END(FFT_YN_IMAG_BASE, FFT_YN_IMAG_SPAN))

/* O ADC so entra no servidor quando o hps_0.h foi GERADO de um .sopcinfo que o
 * tem (a RAM adc_buf e os cinco PIOs) e traz o timestamp do sysid. Nunca
 * escrever esses simbolos a mao: um cabecalho que descreve hardware que nao
 * esta na FPGA leva o servidor a tocar endereco sem escravo, e isso trava o
 * barramento do HPS (ver fpga_init). Sem eles, OP_ADC e recusado sem tocar
 * na FPGA. */
#if defined(ADC_BUF_BASE) && defined(ADC_START_BASE) && defined(ADC_DONE_BASE) && \
    defined(ADC_CONFIG_BASE) && defined(ADC_DIVISOR_BASE) && \
    defined(ADC_NAMOSTRAS_BASE) && defined(ADC_CONTADOR_BASE) && \
    defined(SYSID_QSYS_BASE) && defined(SYSID_QSYS_TIMESTAMP)
#define MORPHE_TEM_ADC 1
#define _MORPHE_END_ADC _MORPHE_END(ADC_BUF_BASE, ADC_BUF_SPAN)
#else
#define MORPHE_TEM_ADC 0
#define _MORPHE_END_ADC 0
#endif

/* O FIR, como o ADC, so entra quando o hps_0.h foi gerado de um .sopcinfo
 * que o tem (tres memorias e quatro PIOs) e traz o timestamp do sysid
 * (MORPHE_TEM_ADC). Sem essa protecao, tocar em 0x40000 num bitstream antigo
 * trava o barramento do HPS. */
#if defined(FIR_X_BASE) && defined(FIR_H_BASE) && defined(FIR_Y_BASE) && \
    defined(FIR_START_BASE) && defined(FIR_DONE_BASE) && \
    defined(FIR_N_TAPS_BASE) && defined(FIR_SW_BASE) && MORPHE_TEM_ADC
#define MORPHE_TEM_FIR 1
#define _MORPHE_END_FIR \
    _MORPHE_MAX3( \
        _MORPHE_END(FIR_X_BASE, FIR_X_SPAN), \
        _MORPHE_END(FIR_H_BASE, FIR_H_SPAN), \
        _MORPHE_END(FIR_Y_BASE, FIR_Y_SPAN))
#else
#define MORPHE_TEM_FIR 0
#define _MORPHE_END_FIR 0
#endif

#define MORPHE_ONCHIP_MMAP_SPAN \
    _MORPHE_ROUND_UP(_MORPHE_MAX3(_MORPHE_END_FFT, _MORPHE_END_ADC, _MORPHE_END_FIR), _MORPHE_PAGE_SIZE)

_Static_assert(FFT_XN_RE_SPAN   >= MORPHE_FFT_N * (int)sizeof(int32_t), "Erro");
_Static_assert(FFT_XN_IMAG_SPAN >= MORPHE_FFT_N * (int)sizeof(int32_t), "Erro");
_Static_assert(FFT_YN_RE_SPAN   >= MORPHE_FFT_N * (int)sizeof(int32_t), "Erro");
_Static_assert(FFT_YN_IMAG_SPAN >= MORPHE_FFT_N * (int)sizeof(int32_t), "Erro");
#if MORPHE_TEM_ADC
_Static_assert(ADC_BUF_SPAN     >= MORPHE_ADC_N_MAX * (int)sizeof(int32_t), "Erro");
#endif
_Static_assert(MORPHE_ONCHIP_MMAP_SPAN <= FPGA_ONCHIP_SPAN + 1, "Erro");

#define FPGA_DONE_TIMEOUT_MS 5000
#define RX_BUF_MAX 16384
#define TX_BUF_MAX 32768

/* A saida complexa da FFT (2 int32 por bin) e o maior payload do servidor:
 * 8 KiB para N=1024. */
_Static_assert(MORPHE_FFT_N * 4 <= RX_BUF_MAX,
               "RX_BUF_MAX nao comporta a entrada da FFT");
_Static_assert(MORPHE_FFT_N * 8 <= TX_BUF_MAX,
               "TX_BUF_MAX nao comporta a saida complexa da FFT");

#if MORPHE_TEM_FIR
_Static_assert(FIR_X_SPAN >= MORPHE_FIR_N_SAMPLES * (int)sizeof(int32_t), "Erro");
_Static_assert(FIR_H_SPAN >= MORPHE_FIR_N_SAMPLES * (int)sizeof(int32_t), "Erro");
_Static_assert(FIR_Y_SPAN >= MORPHE_FIR_N_SAMPLES * (int)sizeof(int32_t), "Erro");
#endif

/* =======================================================================
 * Globais — ponteiros mapeados e fd de /dev/mem
 * ======================================================================= */
static int    g_fd_mem    = -1;

/* Marca de "FPGA preparada". Quem a cria e o morphe-up.sh, por SSH, depois
 * que o quartus_pgm confirmou a programacao do bitstream do Morphe. Fica em
 * /var/run (tmpfs): some sozinha no reboot -- que e exatamente quando o
 * U-Boot devolve a FPGA ao soc_system.rbf de fabrica. */
#define MORPHE_MARCA_FPGA "/var/run/morphe-fpga-preparada"

/* Assinatura do bitstream. Desde 22/10/2026 o ghrd_top liga a constante "MRPH"
 * no h2f_gp_in do HPS, que aparece no registrador GPI do FPGA manager. O
 * registrador e do HPS, nao da ponte: le-lo e seguro com qualquer bitstream,
 * inclusive o de fabrica e com a FPGA sem configuracao. Assim a placa sabe
 * que foi programada mesmo quando quem programou nao foi o morphe-up.sh (o
 * aplicativo, ao abrir) e nao ha marca. Um bitstream de antes disso nao tem a
 * assinatura e continua dependendo da marca. */
#define FPGAMGR_BASE       0xFF706000U
#define FPGAMGR_GPO        0x10U
#define FPGAMGR_GPI        0x14U
#define MORPHE_ASSINATURA  0x4D525048U   /* "MRPH" */

/* Bits de status do filtro FIR nos LEDs (LEDR[9:6] via hps_0_h2f_gp_gp_out) */
#define FIR_LED_OFF        0x0U
#define FIR_LED_LENDO      (1U << 0)     /* LEDR[9]: Lendo arquivo/sinal */
#define FIR_LED_PROC       (1U << 1)     /* LEDR[8]: Processando na FPGA */
#define FIR_LED_GRAVANDO   (1U << 2)     /* LEDR[7]: Gravando saida */
#define FIR_LED_ERRO       (1U << 3)     /* LEDR[6]: Erro */

static volatile uint32_t *g_fpgamgr = NULL;

static void fir_set_leds(uint32_t mask) {
    if (g_fpgamgr) g_fpgamgr[FPGAMGR_GPO / 4] = mask;
}
static int    g_pios_zerados = 0;
static void  *g_fpga_virt = NULL;   
static void  *g_lw_virt   = NULL;   

static int32_t  *g_fft_xn_re   = NULL;
static int32_t  *g_fft_xn_imag = NULL;
static int32_t  *g_fft_yn_re   = NULL;
static int32_t  *g_fft_yn_imag = NULL;

#if MORPHE_TEM_ADC
static volatile uint32_t *g_adc_buf = NULL;   /* escrito pelo FPGA durante a captura */
static volatile uint32_t *g_sysid   = NULL;   /* [0] = id, [1] = timestamp do bitstream */
#endif

static volatile uint32_t *g_pio_fft_start    = NULL;
static volatile uint32_t *g_pio_fft_inverse  = NULL;
static volatile uint32_t *g_pio_fft_done     = NULL;
static volatile uint32_t *g_pio_fft_bfp_exp  = NULL;

#if MORPHE_TEM_ADC
static volatile uint32_t *g_pio_adc_start     = NULL;
static volatile uint32_t *g_pio_adc_done      = NULL;
static volatile uint32_t *g_pio_adc_config    = NULL;
static volatile uint32_t *g_pio_adc_divisor   = NULL;
static volatile uint32_t *g_pio_adc_namostras = NULL;
static volatile uint32_t *g_pio_adc_contador  = NULL;
#endif

#if MORPHE_TEM_FIR
static volatile uint32_t *g_fir_x          = NULL;
static volatile uint32_t *g_fir_h          = NULL;
static volatile uint32_t *g_fir_y          = NULL;
static volatile uint32_t *g_pio_fir_start  = NULL;
static volatile uint32_t *g_pio_fir_done   = NULL;
static volatile uint32_t *g_pio_fir_ntaps  = NULL;
static volatile uint32_t *g_pio_fir_sw     = NULL;
#endif

static struct timespec  g_start_time;
static char             g_hostname[128] = "morphe-server";

/* Diagnostico: forca o bit `inverse` do IP da FFT no caminho do OP_FFT.
 *
 * Serve para responder, sem tocar no protocolo, se o bit esta vivo no
 * bitstream que esta na placa. Com MORPHE_FFT_INVERSE=1 no ambiente, uma
 * FFT comum de um sinal REAL passa a calcular a IDFT desse sinal, que
 * para entrada real e o conjugado da DFT (a menos da escala). Se a parte
 * imaginaria trocar de sinal em bloco, o bit funciona.
 *
 * Vale 0 na operacao normal. */
static int g_fft_force_inverse = 0;

#define LOG(fmt, ...) do { \
    fprintf(stderr, "[morphe] " fmt "\n", ##__VA_ARGS__); \
} while (0)

/* =======================================================================
 * Estado da placa, para a porta de estado (UDP, porta TCP + 1)
 *
 * O laco principal atende uma conexao por vez, entao uma placa ocupada nao
 * responde nem ao OP_PING ate terminar -- e o cliente nao distinguia "placa
 * ocupada" de "placa fora do ar". Uma thread a parte responde por UDP, NA
 * HORA, o que a placa esta fazendo: livre ou ocupada, qual operacao, ha
 * quanto tempo, e quantos computadores a usaram no ultimo minuto. O cliente
 * usa isso para escolher a placa e para explicar uma espera.
 *
 * A thread NAO toca a FPGA (nem le PIO): so estas variaveis e o stat() da
 * marca. Nao ha como ela travar o barramento do HPS.
 * ======================================================================= */
#define MORPHE_ESTADO_RECENTES     32     /* computadores distintos lembrados */
#define MORPHE_ESTADO_JANELA_S     60     /* "recentes" = ultimo minuto */

static pthread_mutex_t g_est_mtx = PTHREAD_MUTEX_INITIALIZER;
static const char     *g_est_op = NULL;            /* NULL = livre */
static struct timespec g_est_desde;                /* inicio da operacao atual */
static char            g_est_cliente[INET_ADDRSTRLEN] = "";
static unsigned long   g_est_atendidas = 0;        /* operacoes (sem PING) */
static struct { uint32_t ip; time_t quando; } g_est_recentes[MORPHE_ESTADO_RECENTES];

static const char *nome_op(uint16_t op) {
    switch (op) {
        case MORPHE_OP_FFT:          return "fft";
        case MORPHE_OP_ADC:          return "adc";
        case MORPHE_OP_ADC_CONTINUO: return "adc_continuo";
        case MORPHE_OP_FIR:          return "fir";
        case MORPHE_OP_FIR_SIGNAL:   return "fir_sinal";
        default:                     return "desconhecida";
    }
}

/* Chamado pelo laco principal antes de atender uma operacao (nao PING). */
static void estado_inicio(uint16_t op, const struct sockaddr_in *peer) {
    struct timespec agora;
    clock_gettime(CLOCK_MONOTONIC, &agora);
    pthread_mutex_lock(&g_est_mtx);
    g_est_op = nome_op(op);
    g_est_desde = agora;
    inet_ntop(AF_INET, &peer->sin_addr, g_est_cliente, sizeof g_est_cliente);
    g_est_atendidas++;
    /* o mesmo computador atualiza a propria entrada; um novo ocupa a mais velha */
    uint32_t ip = peer->sin_addr.s_addr;
    int alvo = 0;
    for (int i = 0; i < MORPHE_ESTADO_RECENTES; i++) {
        if (g_est_recentes[i].ip == ip) { alvo = i; break; }
        if (g_est_recentes[i].quando < g_est_recentes[alvo].quando) alvo = i;
    }
    g_est_recentes[alvo].ip = ip;
    g_est_recentes[alvo].quando = agora.tv_sec;
    pthread_mutex_unlock(&g_est_mtx);
}

static void estado_fim(void) {
    pthread_mutex_lock(&g_est_mtx);
    g_est_op = NULL;
    pthread_mutex_unlock(&g_est_mtx);
}

static int fpga_tem_morphe(void);

static int estado_texto(char *buf, size_t tam, int porta_tcp) {
    struct timespec agora;
    clock_gettime(CLOCK_MONOTONIC, &agora);
    int preparada = fpga_tem_morphe();

    pthread_mutex_lock(&g_est_mtx);
    int recentes = 0;
    for (int i = 0; i < MORPHE_ESTADO_RECENTES; i++)
        if (g_est_recentes[i].ip != 0
            && agora.tv_sec - g_est_recentes[i].quando <= MORPHE_ESTADO_JANELA_S)
            recentes++;
    long ha_ms = g_est_op
        ? (agora.tv_sec - g_est_desde.tv_sec) * 1000L
          + (agora.tv_nsec - g_est_desde.tv_nsec) / 1000000L
        : 0;
    int n = snprintf(buf, tam,
        "service=morphe-status\nversion=1\nhostname=%s\nporta_tcp=%d\n"
        "estado=%s\noperacao=%s\nha_ms=%ld\ncliente=%s\n"
        "clientes_recentes=%d\njanela_s=%d\natendidas=%lu\n"
        "uptime_s=%ld\nfpga_preparada=%d\n",
        g_hostname, porta_tcp,
        g_est_op ? "ocupada" : "livre", g_est_op ? g_est_op : "",
        ha_ms, g_est_op ? g_est_cliente : "",
        recentes, MORPHE_ESTADO_JANELA_S, g_est_atendidas,
        (long) (agora.tv_sec - g_start_time.tv_sec), preparada);
    pthread_mutex_unlock(&g_est_mtx);
    return n;
}

/* A thread da porta de estado. Responde a qualquer datagrama que comece com
 * "MRPS"; ignora o resto. Se a porta nao abrir, o servidor segue sem ela --
 * o cliente cai no metodo antigo (tempo do OP_PING). */
static void *thread_estado(void *arg) {
    int porta_tcp = *(int *) arg;
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    if (s < 0) { LOG("porta de estado: socket falhou (%s)", strerror(errno)); return NULL; }
    struct sockaddr_in a;
    memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_ANY);
    a.sin_port = htons((uint16_t) (porta_tcp + 1));
    if (bind(s, (struct sockaddr *) &a, sizeof a) < 0) {
        LOG("porta de estado: bind na UDP %d falhou (%s) -- seguindo sem ela",
            porta_tcp + 1, strerror(errno));
        close(s);
        return NULL;
    }
    LOG("porta de estado: UDP %d", porta_tcp + 1);
    for (;;) {
        char pedido[64], resp[512];
        struct sockaddr_in de;
        socklen_t lde = sizeof de;
        ssize_t r = recvfrom(s, pedido, sizeof pedido, 0, (struct sockaddr *) &de, &lde);
        if (r < 4 || memcmp(pedido, "MRPS", 4) != 0) continue;
        int n = estado_texto(resp, sizeof resp, porta_tcp);
        if (n > 0) sendto(s, resp, (size_t) n, 0, (struct sockaddr *) &de, lde);
    }
    return NULL;
}

/* =======================================================================
 * I/O de socket
 * ======================================================================= */

static int send_all(int sock, const void *buf, size_t len) {
    const uint8_t *p = (const uint8_t *) buf;
    size_t sent = 0;
    while (sent < len) {
        ssize_t n = send(sock, p + sent, len - sent, 0);
        if (n <= 0) {
            if (n < 0 && errno == EINTR) continue;
            return -1;
        }
        sent += (size_t) n;
    }
    return 0;
}

static int recv_exact(int sock, void *buf, size_t len) {
    uint8_t *p = (uint8_t *) buf;
    size_t got = 0;
    while (got < len) {
        ssize_t n = recv(sock, p + got, len - got, 0);
        if (n == 0) return -1;   
        if (n < 0) {
            if (errno == EINTR) continue;
            return -1;
        }
        got += (size_t) n;
    }
    return 0;
}

static uint32_t u32_from_be(const uint8_t *p) {
    uint32_t be;
    memcpy(&be, p, 4);
    return ntohl(be);
}

static void u32_to_be(uint8_t *p, uint32_t v) {
    uint32_t be = htonl(v);
    memcpy(p, &be, 4);
}

static int32_t i32_from_be(const uint8_t *p) { return (int32_t) u32_from_be(p); }
static void i32_to_be(uint8_t *p, int32_t v) { u32_to_be(p, (uint32_t) v); }

static void f32_to_be(uint8_t *p, float f) {
    uint32_t bits;
    memcpy(&bits, &f, 4);
    u32_to_be(p, bits);
}

/* =======================================================================
 * mmap e desmapeamento
 * ======================================================================= */

static int fpga_init(void) {
    g_fd_mem = open("/dev/mem", O_RDWR | O_SYNC);
    if (g_fd_mem < 0) return -1;

    g_fpga_virt = mmap(NULL, MORPHE_ONCHIP_MMAP_SPAN, PROT_READ | PROT_WRITE,
                       MAP_SHARED, g_fd_mem, FPGA_ONCHIP_BASE);
    if (g_fpga_virt == MAP_FAILED) return -1;

    g_lw_virt = mmap(NULL, LW_BRIDGE_SPAN, PROT_READ | PROT_WRITE,
                     MAP_SHARED, g_fd_mem, LW_BRIDGE_BASE);
    if (g_lw_virt == MAP_FAILED) return -1;

    /* Sem esta pagina o servidor segue so com a marca, como antes.
     * PROT_READ | PROT_WRITE tambem permite escrever FPGAMGR_GPO (status LEDs). */
    void *mgr_pag = mmap(NULL, _MORPHE_PAGE_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, g_fd_mem,
                         FPGAMGR_BASE);
    if (mgr_pag == MAP_FAILED)
        LOG("FPGA manager nao mapeado (%s): so a marca indica FPGA preparada", strerror(errno));
    else {
        g_fpgamgr = (volatile uint32_t *) mgr_pag;
        fir_set_leds(FIR_LED_OFF);
    }

    g_fft_xn_re   = (int32_t *)((char *)g_fpga_virt + FFT_XN_RE_BASE);
    g_fft_xn_imag = (int32_t *)((char *)g_fpga_virt + FFT_XN_IMAG_BASE);
    g_fft_yn_re   = (int32_t *)((char *)g_fpga_virt + FFT_YN_RE_BASE);
    g_fft_yn_imag = (int32_t *)((char *)g_fpga_virt + FFT_YN_IMAG_BASE);

#if MORPHE_TEM_ADC
    g_adc_buf  = (volatile uint32_t *)((char *)g_fpga_virt + ADC_BUF_BASE);

    /* O sysid fica fora da janela LW mapeada acima (0x10000 > LW_BRIDGE_SPAN):
     * pagina propria. Mapear nao acessa nada; a leitura so acontece em
     * handle_adc, depois de fpga_preparada(). */
    void *sysid_pag = mmap(NULL, _MORPHE_PAGE_SIZE, PROT_READ, MAP_SHARED, g_fd_mem,
                           LW_BRIDGE_BASE + SYSID_QSYS_BASE);
    if (sysid_pag == MAP_FAILED) return -1;
    g_sysid = (volatile uint32_t *) sysid_pag;
#endif

#if MORPHE_TEM_FIR
    g_fir_x         = (volatile uint32_t *)((char *)g_fpga_virt + FIR_X_BASE);
    g_fir_h         = (volatile uint32_t *)((char *)g_fpga_virt + FIR_H_BASE);
    g_fir_y         = (volatile uint32_t *)((char *)g_fpga_virt + FIR_Y_BASE);
    g_pio_fir_start = (volatile uint32_t *)((char *)g_lw_virt   + FIR_START_BASE);
    g_pio_fir_done  = (volatile uint32_t *)((char *)g_lw_virt   + FIR_DONE_BASE);
    g_pio_fir_ntaps = (volatile uint32_t *)((char *)g_lw_virt   + FIR_N_TAPS_BASE);
    g_pio_fir_sw    = (volatile uint32_t *)((char *)g_lw_virt   + FIR_SW_BASE);
#endif

    g_pio_fft_start   = (volatile uint32_t *)((char *)g_lw_virt + FFT_WRAPPER_START_BASE);
    g_pio_fft_inverse = (volatile uint32_t *)((char *)g_lw_virt + FFT_INVERSE_BASE);
    g_pio_fft_done    = (volatile uint32_t *)((char *)g_lw_virt + FFT_WRAPPER_DONE_BASE);
    g_pio_fft_bfp_exp = (volatile uint32_t *)((char *)g_lw_virt + FFT_BFP_EXPONENT_BASE);

#if MORPHE_TEM_ADC
    g_pio_adc_start     = (volatile uint32_t *)((char *)g_lw_virt + ADC_START_BASE);
    g_pio_adc_done      = (volatile uint32_t *)((char *)g_lw_virt + ADC_DONE_BASE);
    g_pio_adc_config    = (volatile uint32_t *)((char *)g_lw_virt + ADC_CONFIG_BASE);
    g_pio_adc_divisor   = (volatile uint32_t *)((char *)g_lw_virt + ADC_DIVISOR_BASE);
    g_pio_adc_namostras = (volatile uint32_t *)((char *)g_lw_virt + ADC_NAMOSTRAS_BASE);
    g_pio_adc_contador  = (volatile uint32_t *)((char *)g_lw_virt + ADC_CONTADOR_BASE);
#endif

    /* Nenhum acesso a FPGA aqui. Ate 21/09/2026 este ponto zerava os quatro
     * PIOs de start, e foi isso que derrubou a placa 2 no boot: com o
     * autostart, o servidor sobe 6 s depois do kernel, quando a FPGA ainda
     * carrega o soc_system.rbf de fabrica (o U-Boot o le do cartao), em que
     * esses enderecos nao existem. No Cyclone V, acesso a endereco sem escravo
     * na ponte HPS->FPGA trava o barramento L3 inteiro, sem timeout: a placa
     * some da rede e ate o login na serial congela. O zeramento ficou para
     * fpga_preparada(), que so o faz com a assinatura MRPH ou a marca do
     * morphe-up.sh. */
    LOG("FPGA mapeada. FFT_ONCHIP=%p (%u KiB)", g_fpga_virt, MORPHE_ONCHIP_MMAP_SPAN / 1024U);
    return 0;
}

static int fpga_tem_assinatura(void) {
    return g_fpgamgr && g_fpgamgr[FPGAMGR_GPI / 4] == MORPHE_ASSINATURA;
}

/* 1 se a FPGA esta com o bitstream do Morphe: assinatura no GPI ou marca do
 * morphe-up.sh. So le; serve tambem a thread da porta de estado. */
static int fpga_tem_morphe(void) {
    struct stat st;
    return fpga_tem_assinatura() || stat(MORPHE_MARCA_FPGA, &st) == 0;
}

/* Como fpga_tem_morphe(), e na passagem de "sem Morphe" para "com Morphe"
 * zera os PIOs de start -- o que fpga_init() fazia antes. A passagem pode
 * acontecer mais de uma vez com o servidor no ar: o aplicativo programa a
 * FPGA sem reiniciar o servidor. */
static int fpga_preparada(void) {
    if (!fpga_tem_morphe()) {
        g_pios_zerados = 0;
        return 0;
    }
    if (!g_pios_zerados) {
        *g_pio_fft_start  = 0;
#if MORPHE_TEM_ADC
        /* so se o bitstream carregado tem o ADC: o PIO pode nao existir */
        if (g_sysid[1] == SYSID_QSYS_TIMESTAMP) *g_pio_adc_start = 0;
#endif
#if MORPHE_TEM_FIR
        if (g_sysid[1] == SYSID_QSYS_TIMESTAMP) *g_pio_fir_start = 0;
#endif
        g_pios_zerados = 1;
        LOG("FPGA preparada (%s), PIOs de start zerados",
            fpga_tem_assinatura() ? "assinatura MRPH" : "marca " MORPHE_MARCA_FPGA);
    }
    return 1;
}

static int send_error(int sock, uint16_t opcode, uint16_t status, const char *msg);

static int recusar_sem_fpga(int sock, uint16_t op, const char *nome) {
    char msg[128];
    snprintf(msg, sizeof msg,
             "%s: FPGA nao preparada -- rode ./morphe-up.sh nesta placa", nome);
    LOG("  -> %s (sem assinatura MRPH e sem a marca %s)", msg, MORPHE_MARCA_FPGA);
    return send_error(sock, op, MORPHE_STATUS_FPGA_NAO_PREPARADA, msg);
}

static void fpga_shutdown(void) {
    fir_set_leds(FIR_LED_OFF);
    if (g_fpga_virt) munmap(g_fpga_virt, MORPHE_ONCHIP_MMAP_SPAN);
    if (g_lw_virt)   munmap(g_lw_virt,   LW_BRIDGE_SPAN);
    if (g_fpgamgr)   munmap((void *) g_fpgamgr, _MORPHE_PAGE_SIZE);
    if (g_fd_mem >= 0) close(g_fd_mem);
}

static int wait_done(volatile uint32_t *pio_done, int timeout_ms) {
    struct timespec t0, now;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    while (((*pio_done) & 0x1) == 0) {
        clock_gettime(CLOCK_MONOTONIC, &now);
        long elapsed_ms = (now.tv_sec - t0.tv_sec) * 1000L + (now.tv_nsec - t0.tv_nsec) / 1000000L;
        if (elapsed_ms >= timeout_ms) return -1;
        usleep(50);
    }
    return 0;
}

static int wait_done_low(volatile uint32_t *pio_done, int timeout_ms) {
    struct timespec t0, now;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    while (((*pio_done) & 0x1) != 0) {
        clock_gettime(CLOCK_MONOTONIC, &now);
        long elapsed_ms = (now.tv_sec - t0.tv_sec) * 1000L + (now.tv_nsec - t0.tv_nsec) / 1000000L;
        if (elapsed_ms >= timeout_ms) return -1;
        usleep(10);
    }
    return 0;
}

static long ts_diff_us(const struct timespec *a, const struct timespec *b) {
    return (b->tv_sec  - a->tv_sec)  * 1000000L + (b->tv_nsec - a->tv_nsec) / 1000L;
}

static void build_resp_header(uint8_t hdr[MORPHE_HEADER_SIZE], uint16_t opcode, uint16_t dtype, uint16_t status, uint32_t n_out) {
    u32_to_be(hdr + 0,  MORPHE_MAGIC_RESP);
    uint16_t v;
    v = htons(MORPHE_VERSION);  memcpy(hdr + 4,  &v, 2);
    v = htons(opcode);          memcpy(hdr + 6,  &v, 2);
    v = htons(dtype);           memcpy(hdr + 8,  &v, 2);
    v = htons(status);          memcpy(hdr + 10, &v, 2);
    u32_to_be(hdr + 12, n_out);
    u32_to_be(hdr + 16, 0);     
}

/* Le e descarta o que o cliente ja enviou e o servidor nao vai consumir.
 *
 * Fechar um socket com dados nao lidos no buffer de recepcao faz o kernel
 * mandar RST em vez de FIN. O RST descarta o que ainda estava na fila de
 * saida -- inclusive a resposta de erro recem-enviada -- e o cliente ve
 * "Connection reset by peer" no lugar da mensagem. Era exatamente o que
 * acontecia com um pedido de FFT de tamanho errado: o servidor recusava
 * corretamente, com BAD_SIZE e tudo, e o cliente nunca chegava a ler a
 * recusa; parecia queda do servidor.
 *
 * O teto evita ficar refem de um cliente que continue despejando dados. */
static void drain_pending(int sock) {
    struct timeval espera = { .tv_sec = 0, .tv_usec = 200000 };
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &espera, sizeof espera);

    uint8_t lixo[4096];
    size_t total = 0;
    for (;;) {
        ssize_t r = recv(sock, lixo, sizeof lixo, 0);
        if (r <= 0) break;
        total += (size_t) r;
        if (total > (size_t) RX_BUF_MAX) break;
    }

    struct timeval sem_limite = { .tv_sec = 0, .tv_usec = 0 };
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &sem_limite, sizeof sem_limite);
}

static int send_error(int sock, uint16_t opcode, uint16_t status, const char *msg) {
    uint8_t hdr[MORPHE_HEADER_SIZE];
    size_t msg_len = strlen(msg);
    build_resp_header(hdr, opcode, MORPHE_DTYPE_FLOAT32, status, (uint32_t) msg_len);
    if (send_all(sock, hdr, sizeof hdr) < 0) return -1;
    if (msg_len > 0 && send_all(sock, msg, msg_len) < 0) return -1;
    LOG("  -> erro enviado: status=%u msg=\"%s\"", status, msg);
    drain_pending(sock);
    return 0;
}

#define MORPHE_Q1508_INT_MAX  (((int32_t)1 << 23) - 1) 
#define MORPHE_Q1508_INT_MIN  (-((int32_t)1 << 23))      
#define MORPHE_Q1508_SCALE    (1 << MORPHE_FFT_FRAC_BITS)  

static int32_t saturate_q1508(int32_t v) {
    if (v >  MORPHE_Q1508_INT_MAX) return MORPHE_Q1508_INT_MAX;
    if (v <  MORPHE_Q1508_INT_MIN) return MORPHE_Q1508_INT_MIN;
    return v;
}

static void decode_samples_to_q1508(const uint8_t *buf, uint32_t n, int32_t *out) {
    for (uint32_t i = 0; i < n; i++) out[i] = saturate_q1508(i32_from_be(buf + i * 4));
}


/* =======================================================================
 * Utilities: File Dumpers (.mrph bundles)
 * ======================================================================= */

/* Quantos bundles manter por prefixo. Lido de MORPHE_DUMP_MAX no main(). */
static int g_dump_max = MORPHE_DUMP_MAX_PADRAO;

/* Apaga os bundles mais antigos daquele prefixo, deixando espaco para o que
 * esta prestes a ser gravado. Os nomes carregam %Y%m%d_%H%M%S, entao ordem
 * alfabetica e ordem cronologica e basta apagar os primeiros da lista. */
static void rotate_dumps(const char *prefix, int manter) {
    if (manter <= 0) return;

    struct dirent **lista = NULL;
    int n = scandir(".", &lista, NULL, alphasort);
    if (n < 0) return;

    size_t plen = strlen(prefix);
    #define CASA(nome) ( strlen(nome) > plen + 5 \
                      && strncmp((nome), prefix, plen) == 0 \
                      && (nome)[plen] == '_' \
                      && strcmp((nome) + strlen(nome) - 5, ".mrph") == 0 )

    int casados = 0;
    for (int i = 0; i < n; i++)
        if (CASA(lista[i]->d_name)) casados++;

    int excedente = casados - (manter - 1);   /* -1 abre espaco para o novo */
    for (int i = 0; i < n && excedente > 0; i++) {
        if (CASA(lista[i]->d_name) && unlink(lista[i]->d_name) == 0) excedente--;
    }
    #undef CASA

    for (int i = 0; i < n; i++) free(lista[i]);
    free(lista);
}

static void save_debug_bundle_fft(const char *prefix, uint32_t n_x,
                                  const int32_t *x_re_raw, const int32_t *x_im_raw,
                                  const int32_t *y_re_raw, const int32_t *y_im_raw,
                                  uint32_t exp_raw, int32_t bfp_exp,
                                  float total_scale) {
#if ENABLE_DEBUG_FILES
    if (g_dump_max <= 0) return;
    rotate_dumps(prefix, g_dump_max);

    time_t now = time(NULL);
    struct tm *t = localtime(&now);
    char filename[128];
    char pat[64];
    snprintf(pat, sizeof pat, "%s_%%Y%%m%%d_%%H%%M%%S.mrph", prefix);
    strftime(filename, sizeof(filename), pat, t);
    
    FILE *f = fopen(filename, "w");
    if (!f) {
        LOG("Erro ao criar arquivo de debug %s", filename);
        return;
    }
    
    char timestamp[64];
    strftime(timestamp, sizeof(timestamp), "%Y-%m-%d %H:%M:%S", t);
    
    fprintf(f, "# MORPHE BUNDLE FILE\n");
    fprintf(f, "# saved: %s\n", timestamp);
    fprintf(f, "# title: %s server debug dump\n", prefix);
    fprintf(f, "# sections: 3\n");
    fprintf(f, "# section_names: x, y_raw, y\n");
    fprintf(f, "# bfp_exp_raw: 0x%02X (%u)\n", exp_raw, exp_raw);
    fprintf(f, "# bfp_exp_decoded: %d\n", bfp_exp);
    fprintf(f, "# total_scale: %.8e\n", total_scale);
    fprintf(f, "# q1508_scale: %d\n\n", MORPHE_Q1508_SCALE);
    
    /* Section x: entrada (Q15.8 decodificado para float) */
    fprintf(f, "## section: x\n");
    fprintf(f, "# type: float32\n");
    fprintf(f, "# length: %u\n", n_x);
    fprintf(f, "# format: Q15.8 decoded (raw / 2^%d)\n", MORPHE_FFT_FRAC_BITS);
    fprintf(f, "# columns: n re im\n");
    for (uint32_t i = 0; i < n_x; i++) {
        float re = (float)x_re_raw[i] / (float)MORPHE_Q1508_SCALE;
        float im = (x_im_raw ? (float)x_im_raw[i] : 0.0f) / (float)MORPHE_Q1508_SCALE;
        fprintf(f, "%u\t%.8e\t%.8e\n", i, re, im);
    }
    fprintf(f, "\n");
    
    /* Section y_raw: saida bruta da FFT (inteiros, antes do scaling BFP) */
    fprintf(f, "## section: y_raw\n");
    fprintf(f, "# type: int32\n");
    fprintf(f, "# length: %u\n", n_x);
    fprintf(f, "# format: raw FFT output (before BFP scaling)\n");
    fprintf(f, "# columns: k re im\n");
    for (uint32_t k = 0; k < n_x; k++) {
        fprintf(f, "%u\t%d\t%d\n", k, y_re_raw[k], y_im_raw[k]);
    }
    fprintf(f, "\n");
    
    /* Section y: saida escalada (raw * total_scale) */
    fprintf(f, "## section: y\n");
    fprintf(f, "# type: float32\n");
    fprintf(f, "# length: %u\n", n_x);
    fprintf(f, "# format: scaled (raw * total_scale)\n");
    fprintf(f, "# columns: k re im\n");
    for (uint32_t k = 0; k < n_x; k++) {
        float re = (float)y_re_raw[k] * total_scale;
        float im = (float)y_im_raw[k] * total_scale;
        fprintf(f, "%u\t%.8e\t%.8e\n", k, re, im);
    }
    
    fclose(f);
    LOG("  -> Debug bundle salvo em: %s", filename);
#endif
}


/* Cronometra as tres fases de um request e imprime.
 *
 * O `fpga` e o numero que interessa: o item 13 do RESSALVAS usa o tempo de
 * resposta como indicador de saude do core -- um IP amarrado no tether do
 * OpenCore Plus, ou parado, aparece aqui antes de aparecer no resultado.
 * O `saida` inclui a escrita do bundle .mrph quando ENABLE_DEBUG_FILES
 * esta ligado, que domina o tempo e nao e culpa do hardware. */
static void log_tempos(const char *op, const struct timespec *t0,
                       const struct timespec *t_entrada,
                       const struct timespec *t_fpga,
                       const struct timespec *t_fim) {
    LOG("  -> %s: entrada=%ldus fpga=%ldus saida=%ldus total=%ldus",
        op,
        ts_diff_us(t0, t_entrada),
        ts_diff_us(t_entrada, t_fpga),
        ts_diff_us(t_fpga, t_fim),
        ts_diff_us(t0, t_fim));
}

/* ADC: captura n_x amostras do LTC2308 a fs = 50 MHz / n_h, no
 * adc_captura.v. Sem payload de entrada; a palavra de configuracao do
 * conversor (canal, entrada simples ou diferencial, uni ou bipolar) vem no
 * campo flags do cabecalho.
 *
 * O instante de cada amostra e fixado pelo hardware; o servidor so dispara e
 * espera. A espera cresce com a captura (a 1 kHz, 32768 amostras levam 33 s),
 * por isso o timeout sai da propria duracao e nao do FPGA_DONE_TIMEOUT_MS.
 *
 * A RAM guarda o codigo cru de 12 bits. Em modo bipolar ele e complemento de
 * dois e o sinal e estendido aqui, para o cliente receber o numero com sinal.
 *
 * Antes de tocar em qualquer PIO do ADC, confere o timestamp do sysid contra o
 * do hps_0.h. O sysid existe em todos os bitstreams do Morphe, no mesmo
 * endereco, entao ler e seguro; os PIOs do ADC so existem no bitstream novo.
 * Um servidor novo com o bitstream antigo (o morphe-up ainda nao rodou, ou o
 * .sof nao foi recompilado depois do Generate) recusa aqui em vez de travar
 * o barramento. */
#if !MORPHE_TEM_ADC
static int recusar_sem_adc(int sock, uint16_t op) {
    LOG("ADC request recusado: servidor compilado sem o ADC");
    return send_error(sock, op, MORPHE_STATUS_BAD_OPCODE,
                      "ADC: este servidor foi compilado sem o ADC (o hps_0.h nao tem "
                      "adc_buf: gere o soc_system e rode gen_hps_header.py)");
}
static int handle_adc(int sock, uint16_t dtype, uint32_t n, uint32_t divisor, uint16_t cfg) {
    (void) dtype; (void) n; (void) divisor; (void) cfg;
    return recusar_sem_adc(sock, MORPHE_OP_ADC);
}
static int handle_adc_continuo(int sock, uint16_t dtype, uint32_t n, uint32_t divisor, uint16_t cfg) {
    (void) dtype; (void) n; (void) divisor; (void) cfg;
    return recusar_sem_adc(sock, MORPHE_OP_ADC_CONTINUO);
}
#else
/* O que as duas operacoes do ADC conferem antes de tocar na FPGA. Devolve 1
 * se recusou (a resposta de erro ja foi enviada) e 0 se pode seguir. */
static int adc_recusa(int sock, uint16_t op, uint16_t dtype, uint32_t divisor, uint16_t cfg) {
    if (!fpga_preparada()) { recusar_sem_fpga(sock, op, "ADC"); return 1; }

    uint32_t ts = g_sysid[1];
    if (ts != SYSID_QSYS_TIMESTAMP) {
        char msg[192];
        snprintf(msg, sizeof msg,
                 "ADC: o bitstream na FPGA (sysid %u) nao e o deste servidor (%u) -- "
                 "rode ./morphe-up.sh com o .sof que tem o ADC", ts, SYSID_QSYS_TIMESTAMP);
        LOG("  -> %s", msg);
        send_error(sock, op, MORPHE_STATUS_FPGA_NAO_PREPARADA, msg);
        return 1;
    }
    if (dtype != MORPHE_DTYPE_INT32) {
        send_error(sock, op, MORPHE_STATUS_BAD_DTYPE,
                   "ADC: a resposta e sempre int32 (codigos do conversor)");
        return 1;
    }
    if (divisor < MORPHE_ADC_DIV_MIN || divisor > MORPHE_ADC_DIV_MAX) {
        char msg[128];
        snprintf(msg, sizeof msg, "ADC: divisor fora de [%d, %d] (fs de %d a %d Hz)",
                 MORPHE_ADC_DIV_MIN, MORPHE_ADC_DIV_MAX,
                 MORPHE_ADC_CLK_HZ / MORPHE_ADC_DIV_MAX, MORPHE_ADC_CLK_HZ / MORPHE_ADC_DIV_MIN);
        send_error(sock, op, MORPHE_STATUS_BAD_SIZE, msg);
        return 1;
    }
    if (cfg > 0x3FU || (cfg & MORPHE_ADC_CFG_SLP)) {
        send_error(sock, op, MORPHE_STATUS_BAD_SIZE,
                   "ADC: configuracao invalida (6 bits, SLP = 0)");
        return 1;
    }
    return 0;
}

/* Codigo cru de 12 bits -> inteiro com sinal no modo bipolar. */
static int32_t adc_codigo(uint32_t palavra, int bipolar) {
    int32_t v = (int32_t) (palavra & 0xFFFU);
    if (bipolar && v >= 2048) v -= 4096;
    return v;
}

static int handle_adc(int sock, uint16_t dtype, uint32_t n, uint32_t divisor, uint16_t cfg) {
    LOG("ADC request: n=%u, divisor=%u (fs=%.1f Hz), config=0x%02x",
        n, divisor, divisor ? (double) MORPHE_ADC_CLK_HZ / divisor : 0.0, cfg);

    if (adc_recusa(sock, MORPHE_OP_ADC, dtype, divisor, cfg)) return 0;
    if (n == 0 || n > MORPHE_ADC_N_MAX) {
        char msg[128];
        snprintf(msg, sizeof msg, "ADC: amostras fora de [1, %d] (para mais, use a "
                 "captura continua)", MORPHE_ADC_N_MAX);
        return send_error(sock, MORPHE_OP_ADC, MORPHE_STATUS_BAD_SIZE, msg);
    }

    struct timespec t0, t_entrada, t_fpga, t_fim;
    clock_gettime(CLOCK_MONOTONIC, &t0);

    *g_pio_adc_divisor   = divisor;
    *g_pio_adc_namostras = n;
    *g_pio_adc_config    = cfg;          /* bit 6 = 0: captura unica */
    clock_gettime(CLOCK_MONOTONIC, &t_entrada);

    *g_pio_adc_start = 0;
    usleep(1);
    *g_pio_adc_start = 1;

    /* n+1 quadros (o primeiro e descartado) mais folga de 2 s */
    long duracao_ms = (long) (((uint64_t)(n + 1) * divisor * 1000U) / MORPHE_ADC_CLK_HZ);
    if (wait_done(g_pio_adc_done, (int) duracao_ms + 2000) < 0) {
        *g_pio_adc_start = 0;
        return send_error(sock, MORPHE_OP_ADC, MORPHE_STATUS_FPGA_TIMEOUT, "ADC: timeout");
    }
    *g_pio_adc_start = 0;
    clock_gettime(CLOCK_MONOTONIC, &t_fpga);

    static uint8_t tx_buf[MORPHE_ADC_N_MAX * 4];
    const int bipolar = (cfg & MORPHE_ADC_CFG_UNI) == 0;
    for (uint32_t i = 0; i < n; i++)
        i32_to_be(tx_buf + i * 4, adc_codigo(g_adc_buf[i], bipolar));

    uint8_t hdr[MORPHE_HEADER_SIZE];
    build_resp_header(hdr, MORPHE_OP_ADC, MORPHE_DTYPE_INT32, MORPHE_STATUS_OK, n);
    u32_to_be(hdr + 16, divisor);   /* extra: o divisor usado, fs = 50 MHz / extra */

    if (send_all(sock, hdr, sizeof hdr) < 0) return -1;
    if (send_all(sock, tx_buf, (size_t) n * 4) < 0) return -1;
    clock_gettime(CLOCK_MONOTONIC, &t_fim);

    LOG("  -> ADC OK: %u amostras", n);
    log_tempos("ADC", &t0, &t_entrada, &t_fpga, &t_fim);
    return 0;
}

/* Captura continua: o hardware grava sem parar na RAM, como buffer circular,
 * e este laco copia as amostras novas e as manda em blocos enquanto a captura
 * segue. Nao ha buraco no tempo entre um bloco e outro: quem fixa o instante
 * de cada amostra e o contador de periodo do FPGA, que nao para.
 *
 * O limite passa a ser o servidor acompanhar. A RAM guarda 32768 amostras, ou
 * 164 ms a 200 kHz: se o laco atrasar mais que isso (rede lenta, cliente que
 * nao le), amostras sao sobrescritas antes de copiadas. Isso NUNCA vira buraco
 * silencioso: o contador e relido depois de cada copia, e se o escritor passou
 * do ponto a captura termina com o estado PERDEU. Tudo o que foi enviado antes
 * continua valido e continuo.
 *
 * Termina quando: chegou a n_x amostras (se n_x > 0); o cliente mandou um byte
 * (pedido de parada) ou fechou a conexao; perdeu amostras; ou o contador parou
 * de andar (timeout do hardware). O servidor atende uma conexao por vez, entao
 * a placa fica ocupada durante toda a captura. */
#define MORPHE_ADC_BLOCO_MAX 8192

static int handle_adc_continuo(int sock, uint16_t dtype, uint32_t n_total, uint32_t divisor, uint16_t cfg) {
    LOG("ADC continuo: n=%u%s, divisor=%u (fs=%.1f Hz), config=0x%02x",
        n_total, n_total ? "" : " (ate o cliente parar)", divisor,
        divisor ? (double) MORPHE_ADC_CLK_HZ / divisor : 0.0, cfg);

    if (adc_recusa(sock, MORPHE_OP_ADC_CONTINUO, dtype, divisor, cfg)) return 0;

    /* cliente que para de ler nao pode prender o servidor para sempre */
    struct timeval espera = { .tv_sec = 5, .tv_usec = 0 };
    setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &espera, sizeof espera);

    uint8_t tx_buf_fim_erro[8];
    uint8_t hdr[MORPHE_HEADER_SIZE];
    build_resp_header(hdr, MORPHE_OP_ADC_CONTINUO, MORPHE_DTYPE_INT32, MORPHE_STATUS_OK, 0);
    u32_to_be(hdr + 16, divisor);
    if (send_all(sock, hdr, sizeof hdr) < 0) return -1;

    struct timespec t0, t_ultimo, agora;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    t_ultimo = t0;

    *g_pio_adc_divisor   = divisor;
    *g_pio_adc_namostras = 0;
    *g_pio_adc_config    = cfg | MORPHE_ADC_CFG_CONTINUO;
    /* Em repouso o contador do hardware vale 0 (adc_captura.v, S_DONE). Um
     * periodo maximo de espera garante o repouso mesmo se uma captura acabou
     * de ser interrompida; com o contador em 0 antes do start, nenhuma leitura
     * depois dele pode ver a contagem da captura anterior. */
    *g_pio_adc_start = 0;
    usleep(1100);                                    /* > 1 periodo a 1 kHz */
    if (*g_pio_adc_contador != 0) {
        uint32_t z = 0;
        LOG("  -> contador do ADC nao zerou em repouso");
        u32_to_be(tx_buf_fim_erro, z);
        u32_to_be(tx_buf_fim_erro + 4, MORPHE_ADC_BLOCO_TIMEOUT);
        send_all(sock, tx_buf_fim_erro, 8);
        return 0;
    }
    *g_pio_adc_start = 1;

    const int bipolar = (cfg & MORPHE_ADC_CFG_UNI) == 0;
    const uint32_t n_buf = MORPHE_ADC_N_MAX;               /* potencia de 2 */
    /* sem amostra nova por dois periodos mais 1 s: o hardware parou */
    const long prazo_us = (long) (((uint64_t) divisor * 2U * 1000000U) / MORPHE_ADC_CLK_HZ) + 1000000L;
    /* espera quando nao ha nada novo: ~1/8 da RAM, entre 1 e 20 ms */
    long pausa_us = (long) (((uint64_t) n_buf / 8U * divisor * 1000000U) / MORPHE_ADC_CLK_HZ);
    if (pausa_us < 1000) pausa_us = 1000;
    if (pausa_us > 20000) pausa_us = 20000;

    static uint8_t tx_buf[8 + MORPHE_ADC_BLOCO_MAX * 4];
    uint32_t lidos = 0;          /* mesma aritmetica modular do contador de 32 bits */
    uint64_t enviados = 0;
    uint32_t estado = MORPHE_ADC_BLOCO_FIM;
    int cliente_foi = 0;

    for (;;) {
        char c;
        ssize_t r = recv(sock, &c, 1, MSG_DONTWAIT);
        if (r == 1) { LOG("  -> o cliente pediu para parar"); break; }
        if (r == 0 || (r < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR)) {
            cliente_foi = 1; LOG("  -> o cliente fechou a conexao"); break;
        }

        if (n_total && enviados >= n_total) break;

        uint32_t cont = *g_pio_adc_contador;
        uint32_t disp = cont - lidos;
        if (disp > n_buf) { estado = MORPHE_ADC_BLOCO_PERDEU; break; }
        if (disp == 0) {
            clock_gettime(CLOCK_MONOTONIC, &agora);
            if (ts_diff_us(&t_ultimo, &agora) > prazo_us) { estado = MORPHE_ADC_BLOCO_TIMEOUT; break; }
            usleep((useconds_t) pausa_us);
            continue;
        }
        uint32_t k = disp < MORPHE_ADC_BLOCO_MAX ? disp : MORPHE_ADC_BLOCO_MAX;
        if (n_total && (uint64_t) k > n_total - enviados) k = (uint32_t) (n_total - enviados);

        for (uint32_t i = 0; i < k; i++)
            i32_to_be(tx_buf + 8 + i * 4, adc_codigo(g_adc_buf[(lidos + i) & (n_buf - 1)], bipolar));

        /* o escritor passou da primeira amostra copiada? entao ela pode ter
         * sido sobrescrita durante a copia: descarta o bloco e para */
        if (*g_pio_adc_contador - lidos > n_buf) { estado = MORPHE_ADC_BLOCO_PERDEU; break; }

        u32_to_be(tx_buf + 0, k);
        u32_to_be(tx_buf + 4, MORPHE_ADC_BLOCO_SEGUE);
        if (send_all(sock, tx_buf, 8 + (size_t) k * 4) < 0) {
            cliente_foi = 1; LOG("  -> envio falhou: cliente fora"); break;
        }
        lidos += k;
        enviados += k;
        clock_gettime(CLOCK_MONOTONIC, &t_ultimo);
    }

    /* O quadro em curso termina (no maximo um periodo) e o hardware volta ao
     * repouso. O `done` do modo continuo pisca um ciclo so, curto demais para
     * a leitura por polling: espera-se o periodo, com folga. */
    *g_pio_adc_start = 0;
    usleep((useconds_t) (((uint64_t) divisor * 1000000U) / MORPHE_ADC_CLK_HZ) + 200U);

    if (!cliente_foi) {
        u32_to_be(tx_buf + 0, 0);
        u32_to_be(tx_buf + 4, estado);
        send_all(sock, tx_buf, 8);
    }
    struct timeval sem_limite = { .tv_sec = 0, .tv_usec = 0 };
    setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &sem_limite, sizeof sem_limite);

    clock_gettime(CLOCK_MONOTONIC, &agora);
    double seg = (double) ts_diff_us(&t0, &agora) / 1e6;
    static const char *nomes[] = { "segue", "fim", "PERDEU AMOSTRAS", "TIMEOUT DO HARDWARE" };
    LOG("  -> ADC continuo: %llu amostras em %.2f s, termino: %s",
        (unsigned long long) enviados, seg, estado < 4 ? nomes[estado] : "?");
    return 0;
}

#endif /* MORPHE_TEM_ADC */

/* Dispara o IP da FFT sobre o que ja esta nas SRAMs de entrada e recolhe
 * o resultado. Unico ponto do servidor que fala com o hardware da FFT.
 * O argumento `inverse` so serve ao diagnostico MORPHE_FFT_INVERSE.
 *
 * O wrapper trava o bit `inverse` na borda de subida do `start`
 * (fft_wrapper.v:133), entao a ordem aqui e obrigatoria: escrever o bit,
 * garantir start baixo, e so entao subir o start.
 *
 * Devolve 0 em sucesso e -1 em timeout. Os y_*_raw sao os inteiros como
 * saem da SRAM; total_scale ja combina o expoente BFP com o Q15.8. */
static int fft_run_block(uint32_t n, int inverse,
                         int32_t *y_re_raw, int32_t *y_im_raw,
                         uint32_t *exp_raw_out, int32_t *bfp_exp_out,
                         float *total_scale_out) {
    *g_pio_fft_inverse = inverse ? 1u : 0u;
    *g_pio_fft_start = 0;
    usleep(1);
    *g_pio_fft_start = 1;

    if (wait_done(g_pio_fft_done, FPGA_DONE_TIMEOUT_MS) < 0) {
        *g_pio_fft_start = 0;
        return -1;
    }
    *g_pio_fft_start = 0;

    uint32_t exp_raw = (*g_pio_fft_bfp_exp) & 0x3F;
    int32_t  bfp_exp = (exp_raw & 0x20) ? (int32_t)(exp_raw | 0xFFFFFFC0U) : (int32_t) exp_raw;
    float bfp_scale   = ldexpf(1.0f, -bfp_exp); /* y_real = y_raw * 2^(-exp) */

    for (uint32_t k = 0; k < n; k++) {
        y_re_raw[k] = g_fft_yn_re[k];
        y_im_raw[k] = g_fft_yn_imag[k];
    }

    *exp_raw_out     = exp_raw;
    *bfp_exp_out     = bfp_exp;
    *total_scale_out = bfp_scale / (float) MORPHE_Q1508_SCALE;
    return 0;
}

/* Empacota N bins complexos em float32 big-endian, re e im intercalados:
 * o formato de resposta da FFT. */
static void pack_complex_be(uint8_t *tx, uint32_t n,
                            const int32_t *re_raw, const int32_t *im_raw,
                            float scale) {
    for (uint32_t k = 0; k < n; k++) {
        f32_to_be(tx + k * 8 + 0, (float) re_raw[k] * scale);
        f32_to_be(tx + k * 8 + 4, (float) im_raw[k] * scale);
    }
}

static int handle_fft(int sock, uint16_t dtype, uint32_t n_x) {
    LOG("FFT request: dtype=%u, n_x=%u", dtype, n_x);

    if (!fpga_preparada()) return recusar_sem_fpga(sock, MORPHE_OP_FFT, "FFT");

    if (dtype != MORPHE_DTYPE_INT32) return send_error(sock, MORPHE_OP_FFT, MORPHE_STATUS_BAD_DTYPE, "FFT: use int32 (Q15.8)");
    if (n_x != MORPHE_FFT_N) return send_error(sock, MORPHE_OP_FFT, MORPHE_STATUS_BAD_SIZE, "FFT: N invalido");

    struct timespec t0, t_entrada, t_fpga, t_fim;
    clock_gettime(CLOCK_MONOTONIC, &t0);

    size_t payload_bytes = (size_t) n_x * 4;
    static uint8_t rx_buf[RX_BUF_MAX];
    if (recv_exact(sock, rx_buf, payload_bytes) < 0) return -1;

    static int32_t xn_re_buf[MORPHE_FFT_N];
    decode_samples_to_q1508(rx_buf, n_x, xn_re_buf);

    for (uint32_t i = 0; i < n_x; i++) {
        g_fft_xn_re[i]   = xn_re_buf[i];
        g_fft_xn_imag[i] = 0;
    }
    clock_gettime(CLOCK_MONOTONIC, &t_entrada);

    static int32_t y_re_raw[MORPHE_FFT_N];
    static int32_t y_im_raw[MORPHE_FFT_N];
    uint32_t exp_raw; int32_t bfp_exp; float total_scale;

    if (fft_run_block(n_x, g_fft_force_inverse, y_re_raw, y_im_raw,
                      &exp_raw, &bfp_exp, &total_scale) < 0) {
        return send_error(sock, MORPHE_OP_FFT, MORPHE_STATUS_FPGA_TIMEOUT, "FFT: timeout");
    }
    clock_gettime(CLOCK_MONOTONIC, &t_fpga);
    if (g_fft_force_inverse) LOG("  (rodou com inverse=1 -- diagnostico)");

    static uint8_t tx_buf[TX_BUF_MAX];
    uint8_t hdr[MORPHE_HEADER_SIZE];
    build_resp_header(hdr, MORPHE_OP_FFT, MORPHE_DTYPE_FLOAT32, MORPHE_STATUS_OK, n_x);
    pack_complex_be(tx_buf, n_x, y_re_raw, y_im_raw, total_scale);

    /* Salva bundle de debug (x_im é NULL pois a FFT recebe apenas entrada real) */
    save_debug_bundle_fft("fft", n_x, xn_re_buf, NULL, y_re_raw, y_im_raw,
                          exp_raw, bfp_exp, total_scale);

    if (send_all(sock, hdr, sizeof hdr) < 0) return -1;
    if (send_all(sock, tx_buf, (size_t) n_x * 8) < 0) return -1;
    clock_gettime(CLOCK_MONOTONIC, &t_fim);

    log_tempos("FFT", &t0, &t_entrada, &t_fpga, &t_fim);
    return 0;
}

static int handle_ping(int sock) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    long uptime_s = (long)(now.tv_sec - g_start_time.tv_sec);

    /* adc_n_max = 0 quando o ADC nao pode ser usado agora: servidor compilado
     * sem ele, FPGA ainda sem o bitstream do Morphe, ou bitstream sem o ADC
     * (sysid diferente do hps_0.h). Ler o sysid e seguro com a FPGA preparada. */
    int preparada = fpga_preparada();
    int adc_ok = 0, fir_ok = 0;
#if MORPHE_TEM_ADC
    adc_ok = preparada && g_sysid[1] == SYSID_QSYS_TIMESTAMP;
#endif
#if MORPHE_TEM_FIR
    fir_ok = adc_ok; /* o mesmo bitstream, o mesmo sysid */
#endif

    char body[512];
    int body_len = snprintf(body, sizeof body,
        "service=morphe\nversion=%u\nhostname=%s\nfft_n=%d\nfft_data_bits=%d\n"
        "fft_frac_bits=%d\nadc_n_max=%d\nadc_fs_max=%d\n"
        "adc_fs_min=%d\nfir_n_samples=%d\nuptime_s=%ld\nfpga_preparada=%d\nfpga_assinatura=%d\n",
        MORPHE_VERSION, g_hostname, MORPHE_FFT_N, MORPHE_FFT_DATA_BITS,
        MORPHE_FFT_FRAC_BITS,
        adc_ok ? MORPHE_ADC_N_MAX : 0,
        MORPHE_ADC_CLK_HZ / MORPHE_ADC_DIV_MIN, MORPHE_ADC_CLK_HZ / MORPHE_ADC_DIV_MAX,
        fir_ok ? MORPHE_FIR_N_SAMPLES : 0,
        uptime_s, preparada, fpga_tem_assinatura());

    uint8_t hdr[MORPHE_HEADER_SIZE];
    build_resp_header(hdr, MORPHE_OP_PING, MORPHE_DTYPE_FLOAT32, MORPHE_STATUS_OK, (uint32_t) body_len);

    if (send_all(sock, hdr, sizeof hdr) < 0) return -1;
    if (send_all(sock, body, (size_t) body_len) < 0) return -1;
    return 0;
}

#if !MORPHE_TEM_FIR
static int recusar_sem_fir(int sock, uint16_t op) {
    LOG("FIR request recusado: servidor compilado sem o FIR");
    return send_error(sock, op, MORPHE_STATUS_BAD_OPCODE,
                      "FIR: servidor compilado sem o modulo FIR no hps_0.h "
                      "(gere o soc_system e rode gen_hps_header.py)");
}
static int handle_fir(int sock, uint16_t dtype, uint16_t flags, uint32_t n_x, uint32_t n_h) {
    (void) dtype; (void) flags; (void) n_x; (void) n_h;
    return recusar_sem_fir(sock, MORPHE_OP_FIR);
}
static int handle_fir_signal(int sock, uint16_t dtype, uint16_t flags, uint32_t n_x, uint32_t n_h) {
    (void) dtype; (void) flags; (void) n_x; (void) n_h;
    return recusar_sem_fir(sock, MORPHE_OP_FIR_SIGNAL);
}
#else

typedef struct {
    uint16_t audio_format;
    uint16_t num_channels;
    uint32_t sample_rate;
    uint16_t bits_per_sample;
    uint32_t num_frames;
    double  *samples;
} FirWavData;

static int32_t fir_double_to_q1516(double v) {
    double scaled = llround(v * 65536.0);
    if (scaled >  2147483647.0) return  2147483647;
    if (scaled < -2147483648.0) return -2147483648;
    return (int32_t)scaled;
}

static int fir_read_wav(const char *path, FirWavData *w, char *err_buf, size_t err_tam) {
    FILE *f = fopen(path, "rb");
    if (!f) {
        snprintf(err_buf, err_tam, "nao foi possivel abrir '%s': %s", path, strerror(errno));
        return -1;
    }

    char riff[4], wave[4];
    uint32_t riff_size;
    if (fread(riff, 1, 4, f) != 4 || fread(&riff_size, 4, 1, f) != 1 ||
        fread(wave, 1, 4, f) != 4 || memcmp(riff, "RIFF", 4) || memcmp(wave, "WAVE", 4)) {
        snprintf(err_buf, err_tam, "'%s' nao e um arquivo WAV RIFF valido", path);
        fclose(f); return -1;
    }

    memset(w, 0, sizeof(*w));
    int found_fmt = 0, found_data = 0;
    uint32_t data_size = 0;
    long data_offset = 0;

    while (!found_fmt || !found_data) {
        char id[4];
        uint32_t sz;
        if (fread(id, 1, 4, f) != 4 || fread(&sz, 4, 1, f) != 1) break;
        if (memcmp(id, "fmt ", 4) == 0) {
            uint32_t byte_rate;
            uint16_t block_align;
            if (sz < 16 ||
                fread(&w->audio_format, 2, 1, f) != 1 ||
                fread(&w->num_channels, 2, 1, f) != 1 ||
                fread(&w->sample_rate,  4, 1, f) != 1 ||
                fread(&byte_rate,       4, 1, f) != 1 ||
                fread(&block_align,     2, 1, f) != 1 ||
                fread(&w->bits_per_sample, 2, 1, f) != 1) {
                snprintf(err_buf, err_tam, "chunk 'fmt ' invalido ou incompleto em '%s'", path);
                fclose(f); return -1;
            }
            if (sz > 16) fseek(f, (long)((sz - 16U) + (sz & 1U)), SEEK_CUR);
            found_fmt = 1;
        } else if (memcmp(id, "data", 4) == 0) {
            data_size = sz;
            data_offset = ftell(f);
            found_data = 1;
            if (!found_fmt) fseek(f, (long)(sz + (sz & 1U)), SEEK_CUR);
        } else {
            fseek(f, (long)(sz + (sz & 1U)), SEEK_CUR);
        }
    }

    if (!found_fmt || !found_data || w->num_channels == 0 || w->bits_per_sample == 0) {
        snprintf(err_buf, err_tam,
                 "chunks fmt/data ausentes ou invalidos em '%s' (fmt=%d, data=%d, ch=%u, bps=%u)",
                 path, found_fmt, found_data, w->num_channels, w->bits_per_sample);
        fclose(f); return -1;
    }

    int fmt_ok = (w->audio_format == 1 && (w->bits_per_sample == 16 || w->bits_per_sample == 32))
              || (w->audio_format == 3 && w->bits_per_sample == 32);
    if (!fmt_ok) {
        snprintf(err_buf, err_tam,
                 "formato WAV nao suportado em '%s' (fmt=%u, %u bits, %u canais; "
                 "aceito: PCM 16/32-bit ou Float 32-bit)",
                 path, w->audio_format, w->bits_per_sample, w->num_channels);
        fclose(f); return -1;
    }

    uint32_t bytes_per_sample = w->bits_per_sample / 8;
    uint32_t frame_bytes = bytes_per_sample * w->num_channels;
    if (frame_bytes == 0 || data_size / frame_bytes == 0) {
        snprintf(err_buf, err_tam, "arquivo WAV sem amostras em '%s'", path);
        fclose(f); return -1;
    }
    w->num_frames = data_size / frame_bytes;
    w->samples = (double *)malloc(w->num_frames * sizeof(double));
    if (!w->samples) {
        snprintf(err_buf, err_tam, "sem memoria para %u amostras de '%s'", w->num_frames, path);
        fclose(f); return -1;
    }

    fseek(f, data_offset, SEEK_SET);
    for (uint32_t i = 0; i < w->num_frames; i++) {
        double val = 0.0;
        if (w->audio_format == 1 && w->bits_per_sample == 16) {
            int16_t s = 0;
            if (fread(&s, 2, 1, f) != 1) {
                snprintf(err_buf, err_tam, "arquivo WAV truncado em '%s' (amostra %u/%u)",
                         path, i, w->num_frames);
                free(w->samples); fclose(f); return -1;
            }
            val = (double)s / 32768.0;
        } else if (w->audio_format == 1 && w->bits_per_sample == 32) {
            int32_t s = 0;
            if (fread(&s, 4, 1, f) != 1) {
                snprintf(err_buf, err_tam, "arquivo WAV truncado em '%s' (amostra %u/%u)",
                         path, i, w->num_frames);
                free(w->samples); fclose(f); return -1;
            }
            val = (double)s / 2147483648.0;
        } else {
            float s = 0.0f;
            if (fread(&s, 4, 1, f) != 1) {
                snprintf(err_buf, err_tam, "arquivo WAV truncado em '%s' (amostra %u/%u)",
                         path, i, w->num_frames);
                free(w->samples); fclose(f); return -1;
            }
            val = (double)s;
        }
        if (w->num_channels > 1)
            fseek(f, (long)((w->num_channels - 1) * bytes_per_sample), SEEK_CUR);
        w->samples[i] = val;
    }
    fclose(f);
    return 0;
}

static int fir_write_wav_mono(const char *path, const FirWavData *ref, const double *y) {
    FILE *f = fopen(path, "wb");
    if (!f) return -1;

    uint16_t fmt = ref->audio_format, ch = 1, bps = ref->bits_per_sample;
    uint16_t block_align = ch * (bps / 8);
    uint32_t byte_rate = ref->sample_rate * block_align;
    uint32_t data_size = ref->num_frames * block_align;
    uint32_t riff_size = 36 + data_size, fmt_size = 16;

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
    int err = ferror(f);
    int saved_errno = errno;
    if (fclose(f) != 0 && !err) {
        err = 1;
        saved_errno = errno;
    }
    if (err) errno = saved_errno;
    return err ? -1 : 0;
}

/* tipo: 0=Retangular(127), 1=Hamming(253), 2=Blackman(379), 3=Hanning(253) */
static int fir_gerar_coeficientes(int tipo, double fc, double fs, int32_t *h_q15) {
    int N = (tipo == 0) ? 127 : (tipo == 2) ? 379 : 253;
    double h[MORPHE_FIR_N_TAPS_MAX];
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

    for (int n = 0; n < N; n++)
        h_q15[n] = fir_double_to_q1516(h[n] / soma);
    return N;
}

/* Monta "<dir>/<base>_<filtro>_<fc>Hz.wav" no mesmo diretorio do original */
static void fir_montar_caminho_saida(const char *in_path, const char *filtro,
                                     uint32_t fc_hz, char *out_path, size_t tam) {
    char copia[MORPHE_FIR_PATH_MAX + 1];
    snprintf(copia, sizeof copia, "%s", in_path);

    char *barra = strrchr(copia, '/');
    const char *dir = "";
    char *nome = copia;
    if (barra) {
        *barra = '\0';
        dir = copia;
        nome = barra + 1;
    }

    char *ponto = strrchr(nome, '.');
    if (ponto && strcasecmp(ponto, ".wav") == 0) *ponto = '\0';

    if (dir[0] != '\0')
        snprintf(out_path, tam, "%s/%s_%s_%uHz.wav", dir, nome, filtro, fc_hz);
    else if (barra)
        snprintf(out_path, tam, "/%s_%s_%uHz.wav", nome, filtro, fc_hz);
    else
        snprintf(out_path, tam, "%s_%s_%uHz.wav", nome, filtro, fc_hz);
}

/* Confere FPGA preparada + sysid antes de tocar nos PIOs/memorias do FIR.
 * Devolve 1 se recusou (erro ja enviado) e 0 se pode prosseguir. */
static int fir_checa_fpga(int sock, uint16_t op) {
    if (!fpga_preparada()) {
        recusar_sem_fpga(sock, op, "FIR");
        return 1;
    }
    /* Sem esta conferencia, um servidor novo numa placa com o bitstream
     * antigo escreveria em 0x40000 / 0x130, onde nao ha componente -- e
     * acesso a endereco sem escravo trava o barramento do HPS. */
    uint32_t ts = g_sysid[1];
    if (ts != SYSID_QSYS_TIMESTAMP) {
        char msg[192];
        snprintf(msg, sizeof msg,
                 "FIR: o bitstream na FPGA (sysid %u) nao e o deste servidor (%u) -- "
                 "rode ./morphe-up.sh com o .sof que tem o FIR", ts, SYSID_QSYS_TIMESTAMP);
        LOG("  -> %s", msg);
        send_error(sock, op, MORPHE_STATUS_FPGA_NAO_PREPARADA, msg);
        return 1;
    }
    return 0;
}

/* Resolve o modo do FIR a partir do campo flags (lendo SW[9:7] se modo == SW).
 * modo_efetivo_out recebe 1=RET, 2=HAMM, 3=BLACK, 4=HANN ou 5=OFF. */
static void fir_resolver_modo(uint16_t flags, int *ativo_out, int *tipo_out,
                              uint32_t *modo_efetivo_out) {
    int ativo = 1;
    int tipo  = 1;
    if (flags == MORPHE_FIR_MODO_SW) {
        uint32_t sw = (*g_pio_fir_sw) & 0x7U;
        ativo = (sw & 1U) ? 1 : 0;
        tipo  = (int)((sw >> 1) & 0x3U);
        LOG("  -> Switches SW[9:7] = 0x%X (%s, tipo=%d)", sw, ativo ? "ON" : "OFF", tipo);
    } else if (flags == MORPHE_FIR_MODO_OFF) {
        ativo = 0;
    } else {
        tipo = (int)(flags - 1U);
    }
    *ativo_out = ativo;
    *tipo_out  = tipo;
    *modo_efetivo_out = ativo ? (uint32_t)(tipo + 1) : MORPHE_FIR_MODO_OFF;
}

/* Executa o filtro FIR na FPGA (FIR.v) em blocos de 1024 amostras por
 * overlap-save sobre x_q15[0..num_samples-1] -> y_q15[0..num_samples-1].
 * Devolve 0 em sucesso e -1 em timeout da FPGA. */
static int fir_filtrar_q1516_fpga(const int32_t *x_q15, int32_t *y_q15,
                                  uint32_t num_samples, int tipo,
                                  double fc_hz, double fs_hz) {
    int32_t h_q15[MORPHE_FIR_N_TAPS_MAX];
    int n_taps = fir_gerar_coeficientes(tipo, fc_hz, fs_hz, h_q15);

    /* Garante que o bloco esteja em IDLE (done == 0) antes de carregar h */
    *g_pio_fir_start = 0;
    if (wait_done_low(g_pio_fir_done, FPGA_DONE_TIMEOUT_MS) < 0) return -1;

    *g_pio_fir_ntaps = (uint32_t)n_taps;
    for (int k = 0; k < n_taps; k++) g_fir_h[k] = (uint32_t)h_q15[k];

    int overlap = n_taps - 1;
    int step    = MORPHE_FIR_N_SAMPLES - overlap;

    for (uint32_t pos = 0; pos < num_samples; pos += (uint32_t)step) {
        for (int i = 0; i < MORPHE_FIR_N_SAMPLES; i++) {
            int64_t idx = (int64_t)pos - overlap + i;
            int32_t s = (idx >= 0 && idx < (int64_t)num_samples) ? x_q15[idx] : 0;
            g_fir_x[i] = (uint32_t)s;
        }

        *g_pio_fir_start = 1;
        if (wait_done(g_pio_fir_done, FPGA_DONE_TIMEOUT_MS) < 0) {
            *g_pio_fir_start = 0;
            return -1;
        }

        uint32_t count = (num_samples - pos < (uint32_t)step)
                         ? (num_samples - pos) : (uint32_t)step;
        for (uint32_t j = 0; j < count; j++) {
            y_q15[pos + j] = (int32_t)g_fir_y[overlap + j];
        }

        *g_pio_fir_start = 0;
        if (wait_done_low(g_pio_fir_done, FPGA_DONE_TIMEOUT_MS) < 0) {
            return -1;
        }
    }
    return 0;
}

static int handle_fir(int sock, uint16_t dtype, uint16_t flags, uint32_t n_x, uint32_t n_h) {
    LOG("FIR (.wav) request: flags=%u, path_len=%u, fc=%u Hz", flags, n_x, n_h);

    if (fir_checa_fpga(sock, MORPHE_OP_FIR)) return 0;
    if (dtype != MORPHE_DTYPE_INT32)
        return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_BAD_DTYPE, "FIR: use dtype int32");
    if (n_x == 0 || n_x > MORPHE_FIR_PATH_MAX)
        return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_BAD_SIZE, "FIR: caminho invalido");
    if (flags > MORPHE_FIR_MODO_OFF)
        return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_BAD_SIZE, "FIR: modo invalido");

    struct timespec t0, t_entrada, t_fpga, t_fim;
    clock_gettime(CLOCK_MONOTONIC, &t0);

    char in_path[MORPHE_FIR_PATH_MAX + 1];
    if (recv_exact(sock, in_path, n_x) < 0) return -1;
    in_path[n_x] = '\0';
    LOG("  -> FIR (.wav) caminho recebido: '%s'", in_path);

    fir_set_leds(FIR_LED_LENDO);

    char wav_err[MORPHE_FIR_PATH_MAX + 160];
    FirWavData wav;
    if (fir_read_wav(in_path, &wav, wav_err, sizeof wav_err) != 0) {
        fir_set_leds(FIR_LED_ERRO);
        char msg[MORPHE_FIR_PATH_MAX + 192];
        snprintf(msg, sizeof msg, "FIR: %s", wav_err);
        return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_INTERNAL_ERROR, msg);
    }

    uint32_t fc_hz = (n_h > 0) ? n_h : MORPHE_FIR_FC_DEFAULT;
    if ((double)fc_hz >= 0.5 * (double)wav.sample_rate) {
        fir_set_leds(FIR_LED_ERRO);
        free(wav.samples);
        return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_BAD_SIZE,
                          "FIR: fc deve ser menor que fs/2");
    }

    int ativo = 1, tipo = 1;
    uint32_t modo_efetivo = MORPHE_FIR_MODO_HAMM;
    fir_resolver_modo(flags, &ativo, &tipo, &modo_efetivo);

    static const char *nomes_slug[] = { "retangular", "hamming", "blackman", "hanning" };
    const char *tag_filtro = ativo ? nomes_slug[tipo] : "off";

    char out_path[2 * MORPHE_FIR_PATH_MAX + 64];
    fir_montar_caminho_saida(in_path, tag_filtro, fc_hz, out_path, sizeof out_path);

    double *y_out = (double *)malloc(wav.num_frames * sizeof(double));
    if (!y_out) {
        fir_set_leds(FIR_LED_ERRO);
        free(wav.samples);
        return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_INTERNAL_ERROR, "FIR: sem memoria");
    }

    clock_gettime(CLOCK_MONOTONIC, &t_entrada);
    fir_set_leds(FIR_LED_PROC);

    if (!ativo) {
        memcpy(y_out, wav.samples, wav.num_frames * sizeof(double));
    } else {
        LOG("  -> Filtrando (.wav): %s | fc=%u Hz | fs=%u Hz | %u amostras",
            tag_filtro, fc_hz, wav.sample_rate, wav.num_frames);

        int32_t *x_q15 = (int32_t *)malloc(wav.num_frames * sizeof(int32_t));
        int32_t *y_q15 = (int32_t *)malloc(wav.num_frames * sizeof(int32_t));
        if (!x_q15 || !y_q15) {
            fir_set_leds(FIR_LED_ERRO);
            free(x_q15); free(y_q15); free(y_out); free(wav.samples);
            return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_INTERNAL_ERROR, "FIR: sem memoria");
        }
        for (uint32_t i = 0; i < wav.num_frames; i++)
            x_q15[i] = fir_double_to_q1516(wav.samples[i]);

        int rc = fir_filtrar_q1516_fpga(x_q15, y_q15, wav.num_frames,
                                        tipo, (double)fc_hz, (double)wav.sample_rate);
        free(x_q15);
        if (rc < 0) {
            fir_set_leds(FIR_LED_ERRO);
            free(y_q15); free(y_out); free(wav.samples);
            return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_FPGA_TIMEOUT,
                              "FIR: timeout esperando done");
        }
        for (uint32_t i = 0; i < wav.num_frames; i++)
            y_out[i] = (double)y_q15[i] / 65536.0;
        free(y_q15);
    }

    clock_gettime(CLOCK_MONOTONIC, &t_fpga);
    fir_set_leds(FIR_LED_GRAVANDO);

    int ok_gravar = fir_write_wav_mono(out_path, &wav, y_out);
    int save_errno = ok_gravar != 0 ? errno : 0;
    free(y_out);
    free(wav.samples);

    if (ok_gravar != 0) {
        fir_set_leds(FIR_LED_ERRO);
        char msg[2 * MORPHE_FIR_PATH_MAX + 160];
        snprintf(msg, sizeof msg, "FIR: erro ao salvar '%s': %s",
                 out_path, save_errno ? strerror(save_errno) : "falha de escrita");
        return send_error(sock, MORPHE_OP_FIR, MORPHE_STATUS_INTERNAL_ERROR, msg);
    }

    uint32_t out_len = (uint32_t)strlen(out_path);
    uint8_t hdr[MORPHE_HEADER_SIZE];
    build_resp_header(hdr, MORPHE_OP_FIR, MORPHE_DTYPE_FLOAT32, MORPHE_STATUS_OK, out_len);
    u32_to_be(hdr + 16, modo_efetivo);
    if (send_all(sock, hdr, sizeof hdr) < 0 || send_all(sock, out_path, out_len) < 0) {
        fir_set_leds(FIR_LED_ERRO);
        return -1;
    }

    fir_set_leds(FIR_LED_OFF);
    clock_gettime(CLOCK_MONOTONIC, &t_fim);
    LOG("  -> FIR (.wav) concluido: %s (modo=%u)", out_path, modo_efetivo);
    log_tempos("FIR_WAV", &t0, &t_entrada, &t_fpga, &t_fim);
    return 0;
}

static int handle_fir_signal(int sock, uint16_t dtype, uint16_t flags, uint32_t n_x, uint32_t n_h) {
    LOG("FIR (sinal) request: flags=%u, n_x=%u, fc=%u Hz", flags, n_x, n_h);

    if (fir_checa_fpga(sock, MORPHE_OP_FIR_SIGNAL)) return 0;
    if (dtype != MORPHE_DTYPE_INT32)
        return send_error(sock, MORPHE_OP_FIR_SIGNAL, MORPHE_STATUS_BAD_DTYPE,
                          "FIR_SIGNAL: use dtype int32 (Q15.16)");
    if (n_x == 0 || n_x > MORPHE_FIR_SIGNAL_N_MAX) {
        char msg[128];
        snprintf(msg, sizeof msg, "FIR_SIGNAL: n_x fora de [1, %d]", MORPHE_FIR_SIGNAL_N_MAX);
        return send_error(sock, MORPHE_OP_FIR_SIGNAL, MORPHE_STATUS_BAD_SIZE, msg);
    }
    if (flags > MORPHE_FIR_MODO_OFF)
        return send_error(sock, MORPHE_OP_FIR_SIGNAL, MORPHE_STATUS_BAD_SIZE,
                          "FIR_SIGNAL: modo invalido");

    struct timespec t0, t_entrada, t_fpga, t_fim;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    fir_set_leds(FIR_LED_LENDO);

    uint8_t fs_buf[4];
    if (recv_exact(sock, fs_buf, 4) < 0) {
        fir_set_leds(FIR_LED_ERRO);
        return -1;
    }
    uint32_t fs_hz = u32_from_be(fs_buf);

    size_t payload_bytes = (size_t)n_x * 4U;
    uint8_t *io_buf = (uint8_t *)malloc(payload_bytes);
    if (!io_buf) {
        fir_set_leds(FIR_LED_ERRO);
        return send_error(sock, MORPHE_OP_FIR_SIGNAL, MORPHE_STATUS_INTERNAL_ERROR,
                          "FIR_SIGNAL: sem memoria para buffer de rede");
    }

    if (recv_exact(sock, io_buf, payload_bytes) < 0) {
        fir_set_leds(FIR_LED_ERRO);
        free(io_buf);
        return -1;
    }

    uint32_t fc_hz = (n_h > 0) ? n_h : MORPHE_FIR_FC_DEFAULT;
    if (fs_hz == 0 || (double)fc_hz >= 0.5 * (double)fs_hz) {
        fir_set_leds(FIR_LED_ERRO);
        free(io_buf);
        return send_error(sock, MORPHE_OP_FIR_SIGNAL, MORPHE_STATUS_BAD_SIZE,
                          "FIR_SIGNAL: exige fs > 0 e fc < fs/2");
    }

    int32_t *x_q15 = (int32_t *)malloc((size_t)n_x * sizeof(int32_t));
    int32_t *y_q15 = (int32_t *)malloc((size_t)n_x * sizeof(int32_t));
    if (!x_q15 || !y_q15) {
        fir_set_leds(FIR_LED_ERRO);
        free(x_q15); free(y_q15); free(io_buf);
        return send_error(sock, MORPHE_OP_FIR_SIGNAL, MORPHE_STATUS_INTERNAL_ERROR,
                          "FIR_SIGNAL: sem memoria");
    }
    for (uint32_t i = 0; i < n_x; i++)
        x_q15[i] = i32_from_be(io_buf + (size_t)i * 4U);

    int ativo = 1, tipo = 1;
    uint32_t modo_efetivo = MORPHE_FIR_MODO_HAMM;
    fir_resolver_modo(flags, &ativo, &tipo, &modo_efetivo);

    clock_gettime(CLOCK_MONOTONIC, &t_entrada);
    fir_set_leds(FIR_LED_PROC);

    if (!ativo) {
        memcpy(y_q15, x_q15, (size_t)n_x * sizeof(int32_t));
    } else {
        static const char *nomes_slug[] = { "retangular", "hamming", "blackman", "hanning" };
        LOG("  -> Filtrando (sinal): %s | fc=%u Hz | fs=%u Hz | %u amostras",
            nomes_slug[tipo], fc_hz, fs_hz, n_x);
        if (fir_filtrar_q1516_fpga(x_q15, y_q15, n_x, tipo, (double)fc_hz, (double)fs_hz) < 0) {
            fir_set_leds(FIR_LED_ERRO);
            free(x_q15); free(y_q15); free(io_buf);
            return send_error(sock, MORPHE_OP_FIR_SIGNAL, MORPHE_STATUS_FPGA_TIMEOUT,
                              "FIR_SIGNAL: timeout esperando done");
        }
    }
    free(x_q15);

    clock_gettime(CLOCK_MONOTONIC, &t_fpga);
    fir_set_leds(FIR_LED_GRAVANDO);

    for (uint32_t i = 0; i < n_x; i++)
        i32_to_be(io_buf + (size_t)i * 4U, y_q15[i]);
    free(y_q15);

    uint8_t hdr[MORPHE_HEADER_SIZE];
    build_resp_header(hdr, MORPHE_OP_FIR_SIGNAL, MORPHE_DTYPE_INT32, MORPHE_STATUS_OK, n_x);
    u32_to_be(hdr + 16, modo_efetivo);

    int err = 0;
    if (send_all(sock, hdr, sizeof hdr) < 0 || send_all(sock, io_buf, payload_bytes) < 0)
        err = -1;
    free(io_buf);
    fir_set_leds(err < 0 ? FIR_LED_ERRO : FIR_LED_OFF);
    if (err < 0) return -1;

    clock_gettime(CLOCK_MONOTONIC, &t_fim);
    log_tempos("FIR_SIGNAL", &t0, &t_entrada, &t_fpga, &t_fim);
    return 0;
}
#endif /* MORPHE_TEM_FIR */

static void serve_connection(int sock, const struct sockaddr_in *peer) {
    uint8_t hdr[MORPHE_HEADER_SIZE];
    if (recv_exact(sock, hdr, sizeof hdr) < 0) return;

    uint32_t magic  = u32_from_be(hdr + 0);
    uint16_t ver, opcode, dtype, flags;
    memcpy(&ver,    hdr + 4,  2); ver    = ntohs(ver);
    memcpy(&opcode, hdr + 6,  2); opcode = ntohs(opcode);
    memcpy(&dtype,  hdr + 8,  2); dtype  = ntohs(dtype);
    memcpy(&flags,  hdr + 10, 2); flags  = ntohs(flags);
    uint32_t n_x = u32_from_be(hdr + 12);
    uint32_t n_h = u32_from_be(hdr + 16);

    if (magic != MORPHE_MAGIC_REQ) {
        send_error(sock, opcode, MORPHE_STATUS_BAD_MAGIC, "magic invalido");
        return;
    }
    if (ver != MORPHE_VERSION) {
        send_error(sock, opcode, MORPHE_STATUS_BAD_VERSION, "versao de protocolo nao suportada");
        return;
    }

    /* O PING nao conta como uso: todo cliente sonda todas as placas ao abrir. */
    const int conta = opcode != MORPHE_OP_PING;
    if (conta) estado_inicio(opcode, peer);

    switch (opcode) {
        case MORPHE_OP_FFT:          handle_fft(sock, dtype, n_x); break;
        case MORPHE_OP_ADC:          handle_adc(sock, dtype, n_x, n_h, flags); break;
        case MORPHE_OP_ADC_CONTINUO: handle_adc_continuo(sock, dtype, n_x, n_h, flags); break;
        case MORPHE_OP_PING:         handle_ping(sock); break;
        case MORPHE_OP_FIR:          handle_fir(sock, dtype, flags, n_x, n_h); break;
        case MORPHE_OP_FIR_SIGNAL:   handle_fir_signal(sock, dtype, flags, n_x, n_h); break;
        default:
            send_error(sock, opcode, MORPHE_STATUS_BAD_OPCODE, "opcode desconhecido");
            break;
    }
    if (conta) estado_fim();
}

int main(int argc, char **argv) {
    int port = MORPHE_DEFAULT_PORT;
    if (argc >= 2) port = atoi(argv[1]);

    /* Cliente que fecha a conexao no meio da resposta nao pode matar o
     * servidor: sem isto, o send() seguinte levanta SIGPIPE, cuja acao padrao
     * encerra o processo. Com SIG_IGN o send() so devolve EPIPE. E o jeito
     * normal de a captura continua terminar, e tambem o que acontece quando
     * um aluno fecha a janela durante uma operacao longa. */
    signal(SIGPIPE, SIG_IGN);

    clock_gettime(CLOCK_MONOTONIC, &g_start_time);
    if (gethostname(g_hostname, sizeof g_hostname) != 0) snprintf(g_hostname, sizeof g_hostname, "morphe-server");

    const char *env_dump = getenv("MORPHE_DUMP_MAX");
    if (env_dump && *env_dump) g_dump_max = atoi(env_dump);
    if (g_dump_max > 0)
        LOG("bundles de depuracao: ate %d por operacao, os mais antigos sao apagados",
            g_dump_max);
    else
        LOG("bundles de depuracao desligados (MORPHE_DUMP_MAX=%d)", g_dump_max);

    const char *env_inv = getenv("MORPHE_FFT_INVERSE");
    g_fft_force_inverse = (env_inv && atoi(env_inv) != 0) ? 1 : 0;
    if (g_fft_force_inverse) {
        LOG("DIAGNOSTICO: MORPHE_FFT_INVERSE=1 -- o OP_FFT vai rodar com o");
        LOG("             bit inverse LIGADO. Nao e a operacao normal.");
    }


    if (fpga_init() < 0) return 1;
    atexit(fpga_shutdown);   /* existia desde sempre e nunca era chamada */

    int srv = socket(AF_INET, SOCK_STREAM, 0);
    int one = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof addr);
    addr.sin_family      = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port        = htons((uint16_t) port);

    if (bind(srv, (struct sockaddr *)&addr, sizeof addr) < 0) return 1;
    if (listen(srv, 4) < 0) return 1;

    /* Porta de estado (UDP, porta + 1). Falhar aqui nao impede o servico. */
    static int porta_estado;
    porta_estado = port;
    pthread_t th_estado;
    if (pthread_create(&th_estado, NULL, thread_estado, &porta_estado) == 0)
        pthread_detach(th_estado);
    else
        LOG("porta de estado: a thread nao subiu -- seguindo sem ela");

    LOG("servidor ouvindo na porta %d", port);

    for (;;) {
        struct sockaddr_in peer;
        socklen_t plen = sizeof peer;
        int cli = accept(srv, (struct sockaddr *)&peer, &plen);
        if (cli < 0) continue;
        setsockopt(cli, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
        serve_connection(cli, &peer);
        close(cli);
    }
    return 0;
}


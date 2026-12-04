// ============================================================================
// Copyright (c) 2013 by Terasic Technologies Inc.
// ============================================================================
//
// Permission:
//
//   Terasic grants permission to use and modify this code for use
//   in synthesis for all Terasic Development Boards and Altera Development 
//   Kits made by Terasic.  Other use of this code, including the selling 
//   ,duplication, or modification of any portion is strictly prohibited.
//
// Disclaimer:
//
//   This VHDL/Verilog or C/C++ source code is intended as a design reference
//   which illustrates how these types of functions can be implemented.
//   It is the user's responsibility to verify their design for
//   consistency and functionality through the use of formal
//   verification methods.  Terasic provides no warranty regarding the use 
//   or functionality of this code.
//
// ============================================================================
//           
//  Terasic Technologies Inc
//  9F., No.176, Sec.2, Gongdao 5th Rd, East Dist, Hsinchu City, 30070. Taiwan
//  
//  
//                     web: http://www.terasic.com/  
//                     email: support@terasic.com
//
// ============================================================================
//Date:  Mon Jun 17 20:35:29 2013
// ============================================================================

`define ENABLE_HPS

module ghrd_top(

      ///////// ADC /////////
      output             ADC_CONVST,
      output             ADC_DIN,
      input              ADC_DOUT,
      output             ADC_SCLK,

      ///////// AUD /////////
      input              AUD_ADCDAT,
      inout              AUD_ADCLRCK,
      inout              AUD_BCLK,
      output             AUD_DACDAT,
      inout              AUD_DACLRCK,
      output             AUD_XCK,

      ///////// CLOCK2 /////////
      input              CLOCK2_50,

      ///////// CLOCK3 /////////
      input              CLOCK3_50,

      ///////// CLOCK4 /////////
      input              CLOCK4_50,

      ///////// CLOCK /////////
      input              CLOCK_50,

      ///////// DRAM /////////
      output      [12:0] DRAM_ADDR,
      output      [1:0]  DRAM_BA,
      output             DRAM_CAS_N,
      output             DRAM_CKE,
      output             DRAM_CLK,
      output             DRAM_CS_N,
      inout       [15:0] DRAM_DQ,
      output             DRAM_LDQM,
      output             DRAM_RAS_N,
      output             DRAM_UDQM,
      output             DRAM_WE_N,

      ///////// FAN /////////
      output             FAN_CTRL,

      ///////// FPGA /////////
      output             FPGA_I2C_SCLK,
      inout              FPGA_I2C_SDAT,

      ///////// GPIO /////////
      inout     [35:0]         GPIO_0,
      inout     [35:0]         GPIO_1,
 
      ///////// HEX0 /////////
      output      [6:0]  HEX0,

      ///////// HEX1 /////////
      output      [6:0]  HEX1,

      ///////// HEX2 /////////
      output      [6:0]  HEX2,

      ///////// HEX3 /////////
      output      [6:0]  HEX3,

      ///////// HEX4 /////////
      output      [6:0]  HEX4,

      ///////// HEX5 /////////
      output      [6:0]  HEX5,

`ifdef ENABLE_HPS
      ///////// HPS /////////
      inout              HPS_CONV_USB_N,
      output      [14:0] HPS_DDR3_ADDR,
      output      [2:0]  HPS_DDR3_BA,
      output             HPS_DDR3_CAS_N,
      output             HPS_DDR3_CKE,
      output             HPS_DDR3_CK_N,
      output             HPS_DDR3_CK_P,
      output             HPS_DDR3_CS_N,
      output      [3:0]  HPS_DDR3_DM,
      inout       [31:0] HPS_DDR3_DQ,
      inout       [3:0]  HPS_DDR3_DQS_N,
      inout       [3:0]  HPS_DDR3_DQS_P,
      output             HPS_DDR3_ODT,
      output             HPS_DDR3_RAS_N,
      output             HPS_DDR3_RESET_N,
      input              HPS_DDR3_RZQ,
      output             HPS_DDR3_WE_N,
      output             HPS_ENET_GTX_CLK,
      inout              HPS_ENET_INT_N,
      output             HPS_ENET_MDC,
      inout              HPS_ENET_MDIO,
      input              HPS_ENET_RX_CLK,
      input       [3:0]  HPS_ENET_RX_DATA,
      input              HPS_ENET_RX_DV,
      output      [3:0]  HPS_ENET_TX_DATA,
      output             HPS_ENET_TX_EN,
      inout       [3:0]  HPS_FLASH_DATA,
      output             HPS_FLASH_DCLK,
      output             HPS_FLASH_NCSO,
      inout              HPS_GSENSOR_INT,
      inout              HPS_I2C1_SCLK,
      inout              HPS_I2C1_SDAT,
      inout              HPS_I2C2_SCLK,
      inout              HPS_I2C2_SDAT,
      inout              HPS_I2C_CONTROL,
      inout              HPS_KEY,
      inout              HPS_LED,
      inout              HPS_LTC_GPIO,
      output             HPS_SD_CLK,
      inout              HPS_SD_CMD,
      inout       [3:0]  HPS_SD_DATA,
      output             HPS_SPIM_CLK,
      input              HPS_SPIM_MISO,
      output             HPS_SPIM_MOSI,
      inout              HPS_SPIM_SS,
      input              HPS_UART_RX,
      output             HPS_UART_TX,
      input              HPS_USB_CLKOUT,
      inout       [7:0]  HPS_USB_DATA,
      input              HPS_USB_DIR,
      input              HPS_USB_NXT,
      output             HPS_USB_STP,
`endif /*ENABLE_HPS*/

      ///////// IRDA /////////
      input              IRDA_RXD,
      output             IRDA_TXD,

      ///////// KEY /////////
      input       [3:0]  KEY,

      ///////// LEDR /////////
      output      [9:0]  LEDR,

      ///////// PS2 /////////
      inout              PS2_CLK,
      inout              PS2_CLK2,
      inout              PS2_DAT,
      inout              PS2_DAT2,

      ///////// SW /////////
      input       [9:0]  SW,

      ///////// TD /////////
      input              TD_CLK27,
      input      [7:0]  TD_DATA,
      input              TD_HS,
      output             TD_RESET_N,
      input              TD_VS,

      ///////// VGA /////////
      output      [7:0]  VGA_B,
      output             VGA_BLANK_N,
      output             VGA_CLK,
      output      [7:0]  VGA_G,
      output             VGA_HS,
      output      [7:0]  VGA_R,
      output             VGA_SYNC_N,
      output             VGA_VS,

      ///////// UART /////////	
      output             UART_TX,
      input              UART_RX,
      output             UART_RTS,
      input              UART_CTS,

      ///////// QSPI /////////	
      output             QSPI_FLASH_SCLK,
      inout   [ 3: 0]    QSPI_FLASH_DATA,
      output             QSPI_FLASH_CE_n,

      ///////// RISC-V JTAG /////////
      input              RISCV_JTAG_TCK,
      input              RISCV_JTAG_TDI,
      output             RISCV_JTAG_TDO,
      input              RISCV_JTAG_TMS 
);

// internal wires and registers declaration
wire [3:0]  fpga_debounced_buttons;
wire [9:0]  fpga_led_internal;
wire        hps_fpga_reset_n;
wire [2:0]  hps_reset_req;
wire        hps_cold_reset;
wire        hps_warm_reset;
wire        hps_debug_reset;
wire [27:0] stm_hw_events;

// connection of internal logics
assign stm_hw_events = {{3{1'b0}}, SW, fpga_led_internal, fpga_debounced_buttons};

/* ===========================================================================================
 * ===========================================================================================
 * CUSTOM DSP ACCELERATORS
 * ===========================================================================================
 * =========================================================================================== */

/* -------------------------------------------------------------------------------------------
 * 1. GLOBAL PARAMETERS
 * ------------------------------------------------------------------------------------------- */
// --- Assinatura do bitstream ---
// "MRPH" em ASCII, no h2f_gp_in do HPS: o servidor le no GPI do FPGA manager
// para saber se a FPGA esta com o bitstream do Morphe.
localparam MORPHE_ASSINATURA = 32'h4D525048;

// --- FFT Parameters ---
localparam FFT_CLOG4_DATA_WIDTH = 4;
localparam FFT_DATA_WIDTH       = 32;
localparam FFT_ADDRESS_WIDTH    = 10;

// --- ADC (captura do LTC2308 a fs fixa, adc_captura.v) ---
localparam ADC_ADDR_WIDTH = 15;         // 32768 amostras na RAM adc_buf
localparam ADC_DIV_MIN    = 250;        // 50 MHz / 250 = 200 kHz, a fs maxima


/* -------------------------------------------------------------------------------------------
 * 2. FFT PERIPHERAL SIGNALS
 * ------------------------------------------------------------------------------------------- */
// --- Control & Status ---
wire                      fft_inverse;
wire                      fft_wrapper_start;
wire                      fft_wrapper_done;
wire [5:0]                fft_bfp_exponent;

wire                      reset_n_hn = 1'b1;
wire                      reset_n_xn = 1'b1;
wire                      reset_n_yn = 1'b1;

// --- SRAM Interface: X[n] Real ---
wire [FFT_ADDRESS_WIDTH-1:0]    fft_xn_re_address;
wire                            fft_xn_re_clken;
wire                            fft_xn_re_chipselect;
wire                            fft_xn_re_write;
wire [FFT_DATA_WIDTH-1:0]       fft_xn_re_readdata;
wire [FFT_DATA_WIDTH-1:0]       fft_xn_re_writedata;
wire [FFT_CLOG4_DATA_WIDTH-1:0] fft_xn_re_byteenable = {FFT_CLOG4_DATA_WIDTH{1'b1}};

// --- SRAM Interface: X[n] Imaginary ---
wire [FFT_ADDRESS_WIDTH-1:0]    fft_xn_imag_address;
wire                            fft_xn_imag_clken;
wire                            fft_xn_imag_chipselect;
wire                            fft_xn_imag_write;
wire [FFT_DATA_WIDTH-1:0]       fft_xn_imag_readdata;
wire [FFT_DATA_WIDTH-1:0]       fft_xn_imag_writedata;
wire [FFT_CLOG4_DATA_WIDTH-1:0] fft_xn_imag_byteenable = {FFT_CLOG4_DATA_WIDTH{1'b1}};

// --- SRAM Interface: Y[n] Real ---
wire [FFT_ADDRESS_WIDTH-1:0]    fft_yn_re_address;
wire                            fft_yn_re_clken;
wire                            fft_yn_re_chipselect;
wire                            fft_yn_re_write;
wire [FFT_DATA_WIDTH-1:0]       fft_yn_re_readdata;
wire [FFT_DATA_WIDTH-1:0]       fft_yn_re_writedata;
wire [FFT_CLOG4_DATA_WIDTH-1:0] fft_yn_re_byteenable = {FFT_CLOG4_DATA_WIDTH{1'b1}};

// --- SRAM Interface: Y[n] Imaginary ---
wire [FFT_ADDRESS_WIDTH-1:0]    fft_yn_imag_address;
wire                            fft_yn_imag_clken;
wire                            fft_yn_imag_chipselect;
wire                            fft_yn_imag_write;
wire [FFT_DATA_WIDTH-1:0]       fft_yn_imag_readdata;
wire [FFT_DATA_WIDTH-1:0]       fft_yn_imag_writedata;
wire [FFT_CLOG4_DATA_WIDTH-1:0] fft_yn_imag_byteenable = {FFT_CLOG4_DATA_WIDTH{1'b1}};


/* -------------------------------------------------------------------------------------------
 * 3. ADC (CAPTURA) PERIPHERAL SIGNALS
 * ------------------------------------------------------------------------------------------- */
// --- Controle e status ---
wire                              adc_start;
wire                              adc_done;
wire [6:0]                        adc_config;      // [5:0] palavra do LTC2308 (S/D O/S S1 S0 UNI SLP); [6] continuo
wire [31:0]                       adc_divisor;     // fs = 50 MHz / divisor
wire [15:0]                       adc_namostras;
wire [31:0]                       adc_contador;    // amostras ja na RAM (buffer circular no modo continuo)

// --- SRAM de captura: o FPGA escreve, o HPS le ---
wire [ADC_ADDR_WIDTH-1:0]         adc_buf_address;
wire                              adc_buf_clken;
wire                              adc_buf_chipselect;
wire                              adc_buf_write;
wire [31:0]                       adc_buf_readdata;
wire [31:0]                       adc_buf_writedata;
wire [3:0]                        adc_buf_byteenable = 4'b1111;

assign adc_buf_chipselect = 1'b1;
assign adc_buf_clken      = 1'b1;

// --- Modulo FIR: parametros e fios ---
localparam FIR_DATA_WIDTH = 32;
localparam FIR_ADDR_WIDTH = 10;
localparam FIR_N_SAMPLES  = 1024;
localparam FIR_N_TAPS     = 32;

// Controle (PIOs)
wire fir_start; // HPS -> FPGA
wire fir_done;  // FPGA -> HPS
wire [FIR_ADDR_WIDTH-1:0] fir_n_taps;

// SRAM x[n]: HPS escreve, FIR le
wire [FIR_ADDR_WIDTH-1:0] fir_x_address;
wire                      fir_x_clken;
wire                      fir_x_chipselect;
wire                      fir_x_write;
wire [FIR_DATA_WIDTH-1:0] fir_x_readdata;
wire [FIR_DATA_WIDTH-1:0] fir_x_writedata  = 32'd0;
wire [3:0]                fir_x_byteenable = 4'b1111;

// SRAM h[k]: HPS escreve, FIR le
wire [FIR_ADDR_WIDTH-1:0] fir_h_address;
wire                      fir_h_clken;
wire                      fir_h_chipselect;
wire                      fir_h_write;
wire [FIR_DATA_WIDTH-1:0] fir_h_readdata;
wire [FIR_DATA_WIDTH-1:0] fir_h_writedata  = 32'd0;
wire [3:0]                fir_h_byteenable = 4'b1111;

// SRAM y[n]: FIR escreve, HPS le
wire [FIR_ADDR_WIDTH-1:0] fir_y_address;
wire                      fir_y_clken;
wire                      fir_y_chipselect;
wire                      fir_y_write;
wire [FIR_DATA_WIDTH-1:0] fir_y_readdata;
wire [FIR_DATA_WIDTH-1:0] fir_y_writedata;
wire [3:0]                fir_y_byteenable = 4'b1111;


/* ===========================================================================================
 * ===========================================================================================
 * CUSTOM DSP MODULES (INSTANTIATIONS)
 * ===========================================================================================
 * =========================================================================================== */

// ===========================================================================================
// INSTANTIATION: ADC (captura do LTC2308)
// ===========================================================================================
// Substitui o adcltc2308_controller do University Program, que estava comentado
// aqui: aquele converte em varredura livre e nao tem instante de amostragem
// definido (docs/ADC.md). Este dispara cada conversao exatamente a cada
// `adc_divisor` ciclos e guarda as amostras na RAM adc_buf -- de uma vez (ate
// 32768) ou sem parar, com a RAM como buffer circular (adc_config[6]).
adc_captura #(
    .ADDR_BITS (ADC_ADDR_WIDTH),
    .DIV_MIN   (ADC_DIV_MIN)
) adc_inst (
    .clk        (CLOCK_50),
    .reset_n    (hps_fpga_reset_n),

    // PIOs de controle
    .start      (adc_start),         // HPS -> FPGA
    .done       (adc_done),          // FPGA -> HPS
    .divisor    (adc_divisor),
    .n_amostras (adc_namostras),
    .config_adc (adc_config[5:0]),
    .continuo   (adc_config[6]),
    .contador   (adc_contador),

    // LTC2308
    .adc_convst (ADC_CONVST),
    .adc_sclk   (ADC_SCLK),
    .adc_din    (ADC_DIN),
    .adc_dout   (ADC_DOUT),

    // SRAM de captura (porta do FPGA)
    .ram_address    (adc_buf_address),
    .ram_wdata      (adc_buf_writedata),
    .ram_write      (adc_buf_write),
    .ram_chipselect (),              // sempre 1 (adc_captura.v)
    .ram_clken      ()
);

// I2C do codec de audio (nao usado nesta versao) em alta impedancia: sem
// driver, o Quartus prende FPGA_I2C_SCLK em GND, e um SCL preso em 0 deixa o
// barramento morto se o multiplexador (HPS_I2C_CONTROL) virar para a FPGA.
assign FPGA_I2C_SCLK = 1'bz;
assign FPGA_I2C_SDAT = 1'bz;

// Status do filtro FIR nos LEDs vermelhos da esquerda (via HPS gp_out[3:0]):
//   LEDR[9] = Lendo       (hps_gpo[0])
//   LEDR[8] = Processando (hps_gpo[1] ou bloco FIR ativo em hardware)
//   LEDR[7] = Gravando    (hps_gpo[2])
//   LEDR[6] = Erro        (hps_gpo[3])
//   LEDR[5:4] = apagados
//   LEDR[3:0] = debug da FFT
wire [31:0] hps_gpo;
wire [3:0]  fft_debug_state;
assign LEDR[9]   = hps_gpo[0];
assign LEDR[8]   = hps_gpo[1] | (fir_start & ~fir_done);
assign LEDR[7]   = hps_gpo[2];
assign LEDR[6]   = hps_gpo[3];
assign LEDR[5:4] = 2'b00;
assign LEDR[3:0] = fft_debug_state;

// ===========================================================================================
// INSTANTIATION: FFT Wrapper
// ===========================================================================================
fft_wrapper #(
    .FFT_N      (1 << FFT_ADDRESS_WIDTH), // 1024 points (derived from 10 address bits)
    .SRAM_DATA_WIDTH(32),
    .FFT_DATA_WIDTH (24),         // 16 bits
    .ADDR_BITS  (FFT_ADDRESS_WIDTH),      // 10 bits
    .EXP_WIDTH  (6)
) u_fft_wrapper (
    .clk        (CLOCK_50),
    .reset_n    (hps_fpga_reset_n),

    // Interface de controle (PIOs do HPS)
    .start                  (fft_wrapper_start),
    .inverse                (fft_inverse),
    .done                   (fft_wrapper_done),
    .fft_exponent           (fft_bfp_exponent),

    // Input SRAM Real — porta B (leitura pelo FPGA)
    .in_real_mem_address    (fft_xn_re_address),
    .in_real_mem_write      (fft_xn_re_write),
    .in_real_clken          (fft_xn_re_clken),
    .in_real_chipselect     (fft_xn_re_chipselect),
    .in_real_sram_readdata  (fft_xn_re_readdata),

    // Input SRAM Imag — porta B (leitura pelo FPGA)
    .in_imag_mem_address    (fft_xn_imag_address),
    .in_imag_mem_write      (fft_xn_imag_write),
    .in_imag_clken          (fft_xn_imag_clken),
    .in_imag_chipselect     (fft_xn_imag_chipselect),
    .in_imag_sram_readdata  (fft_xn_imag_readdata),

    // Output SRAM Real — porta B (escrita pelo FPGA)
    .out_real_mem_address   (fft_yn_re_address),
    .out_real_mem_wdata     (fft_yn_re_writedata),
    .out_real_mem_write     (fft_yn_re_write),
    .out_real_clken         (fft_yn_re_clken),
    .out_real_chipselect    (fft_yn_re_chipselect),

    // Output SRAM Imag — porta B (escrita pelo FPGA)
    .out_imag_mem_address   (fft_yn_imag_address),
    .out_imag_mem_wdata     (fft_yn_imag_writedata),
    .out_imag_mem_write     (fft_yn_imag_write),
    .out_imag_clken         (fft_yn_imag_clken),
    .out_imag_chipselect    (fft_yn_imag_chipselect),

    // Debug (Optional)
    .debug_state            (fft_debug_state) // Leave unconnected if not routing to LEDs
);


/* ===========================================================================================
 * ===========================================================================================
 * PLATFORM DESIGNER SYSTEM (HPS-FPGA BRIDGE)
 * ===========================================================================================
 * =========================================================================================== */

soc_system u0 (
    // =======================================================================================
    //  CUSTOM DSP EXPORTS: FAST FOURIER TRANSFORM (FFT)
    // =======================================================================================
    // Control
    .fft_inverse_export       (fft_inverse),            // fft_inverse.export
    .fft_wrapper_start_export (fft_wrapper_start),      // fft_wrapper_start.export
    .fft_wrapper_done_export  (fft_wrapper_done),       // fft_wrapper_done.export  
    .fft_bfp_exponent_export  (fft_bfp_exponent),       // fft_bfp_exponent.export
    
    // Memory: X[n] Real
    .fft_xn_re_address        (fft_xn_re_address),      // fft_xn_re.address
    .fft_xn_re_clken          (fft_xn_re_clken),        //          .clken
    .fft_xn_re_chipselect     (fft_xn_re_chipselect),   //          .chipselect
    .fft_xn_re_write          (fft_xn_re_write),        //          .write
    .fft_xn_re_readdata       (fft_xn_re_readdata),     //          .readdata
    .fft_xn_re_writedata      (fft_xn_re_writedata),    //          .writedata
    .fft_xn_re_byteenable     (fft_xn_re_byteenable),   //          .byteenable
    
    // Memory: X[n] Imaginary
    .fft_xn_imag_address      (fft_xn_imag_address),    // fft_xn_imag.address
    .fft_xn_imag_clken        (fft_xn_imag_clken),      //            .clken
    .fft_xn_imag_chipselect   (fft_xn_imag_chipselect), //            .chipselect
    .fft_xn_imag_write        (fft_xn_imag_write),      //            .write
    .fft_xn_imag_readdata     (fft_xn_imag_readdata),   //            .readdata
    .fft_xn_imag_writedata    (fft_xn_imag_writedata),  //            .writedata
    .fft_xn_imag_byteenable   (fft_xn_imag_byteenable), //            .byteenable
    
    // Memory: Y[n] Real
    .fft_yn_re_address        (fft_yn_re_address),      // fft_yn_re.address
    .fft_yn_re_clken          (fft_yn_re_clken),        //          .clken
    .fft_yn_re_chipselect     (fft_yn_re_chipselect),   //          .chipselect
    .fft_yn_re_write          (fft_yn_re_write),        //          .write
    .fft_yn_re_readdata       (fft_yn_re_readdata),     //          .readdata
    .fft_yn_re_writedata      (fft_yn_re_writedata),    //          .writedata
    .fft_yn_re_byteenable     (fft_yn_re_byteenable),   //          .byteenable

    // Memory: Y[n] Imaginary
    .fft_yn_imag_address      (fft_yn_imag_address),    // fft_yn_imag.address
    .fft_yn_imag_clken        (fft_yn_imag_clken),      //            .clken
    .fft_yn_imag_chipselect   (fft_yn_imag_chipselect), //            .chipselect
    .fft_yn_imag_write        (fft_yn_imag_write),      //            .write
    .fft_yn_imag_readdata     (fft_yn_imag_readdata),   //            .readdata
    .fft_yn_imag_writedata    (fft_yn_imag_writedata),  //            .writedata
    .fft_yn_imag_byteenable   (fft_yn_imag_byteenable), //            .byteenable
    
    // ======================================================
    //  CUSTOM DSP EXPORTS: ADC (captura)
    // ======================================================
    .adc_start_export        (adc_start),
    .adc_done_export         (adc_done),
    .adc_config_export       (adc_config),
    .adc_divisor_export      (adc_divisor),
    .adc_namostras_export    (adc_namostras),
    .adc_contador_export     (adc_contador),

    .adc_buf_address         (adc_buf_address),
    .adc_buf_clken           (adc_buf_clken),
    .adc_buf_chipselect      (adc_buf_chipselect),
    .adc_buf_write           (adc_buf_write),
    .adc_buf_readdata        (adc_buf_readdata),
    .adc_buf_writedata       (adc_buf_writedata),
    .adc_buf_byteenable      (adc_buf_byteenable),


    
    // =======================================================================================
    //  STANDARD HPS/GHRD SIGNALS
    // =======================================================================================
    .clk_clk                               ( CLOCK_50           ),  //                            clk.clk
    .reset_reset_n                         ( hps_fpga_reset_n   ),  //                          reset.reset_n
    
    .memory_mem_a                          ( HPS_DDR3_ADDR  ),      //                         memory.mem_a
    .memory_mem_ba                         ( HPS_DDR3_BA    ),      //                               .mem_ba
    .memory_mem_ck                         ( HPS_DDR3_CK_P  ),      //                               .mem_ck
    .memory_mem_ck_n                       ( HPS_DDR3_CK_N  ),      //                               .mem_ck_n
    .memory_mem_cke                        ( HPS_DDR3_CKE   ),      //                               .mem_cke
    .memory_mem_cs_n                       ( HPS_DDR3_CS_N  ),      //                               .mem_cs_n
    .memory_mem_ras_n                      ( HPS_DDR3_RAS_N ),      //                               .mem_ras_n
    .memory_mem_cas_n                      ( HPS_DDR3_CAS_N ),      //                               .mem_cas_n
    .memory_mem_we_n                       ( HPS_DDR3_WE_N  ),      //                               .mem_we_n
    .memory_mem_reset_n                    ( HPS_DDR3_RESET_N   ),  //                               .mem_reset_n
    .memory_mem_dq                         ( HPS_DDR3_DQ    ),      //                               .mem_dq
    .memory_mem_dqs                        ( HPS_DDR3_DQS_P ),      //                               .mem_dqs
    .memory_mem_dqs_n                      ( HPS_DDR3_DQS_N ),      //                               .mem_dqs_n
    .memory_mem_odt                        ( HPS_DDR3_ODT   ),      //                               .mem_odt
    .memory_mem_dm                         ( HPS_DDR3_DM    ),      //                               .mem_dm
    .memory_oct_rzqin                      ( HPS_DDR3_RZQ   ),      //                               .oct_rzqin

    .hps_0_hps_io_hps_io_emac1_inst_TX_CLK ( HPS_ENET_GTX_CLK),     //                   hps_0_hps_io.hps_io_emac1_inst_TX_CLK
    .hps_0_hps_io_hps_io_emac1_inst_TXD0   ( HPS_ENET_TX_DATA[0] ), //                               .hps_io_emac1_inst_TXD0
    .hps_0_hps_io_hps_io_emac1_inst_TXD1   ( HPS_ENET_TX_DATA[1] ), //                               .hps_io_emac1_inst_TXD1
    .hps_0_hps_io_hps_io_emac1_inst_TXD2   ( HPS_ENET_TX_DATA[2] ), //                               .hps_io_emac1_inst_TXD2
    .hps_0_hps_io_hps_io_emac1_inst_TXD3   ( HPS_ENET_TX_DATA[3] ), //                               .hps_io_emac1_inst_TXD3
    .hps_0_hps_io_hps_io_emac1_inst_RXD0   ( HPS_ENET_RX_DATA[0] ), //                               .hps_io_emac1_inst_RXD0
    .hps_0_hps_io_hps_io_emac1_inst_MDIO   ( HPS_ENET_MDIO ),       //                               .hps_io_emac1_inst_MDIO
    .hps_0_hps_io_hps_io_emac1_inst_MDC    ( HPS_ENET_MDC  ),       //                               .hps_io_emac1_inst_MDC
    .hps_0_hps_io_hps_io_emac1_inst_RX_CTL ( HPS_ENET_RX_DV),       //                               .hps_io_emac1_inst_RX_CTL
    .hps_0_hps_io_hps_io_emac1_inst_TX_CTL ( HPS_ENET_TX_EN),       //                               .hps_io_emac1_inst_TX_CTL
    .hps_0_hps_io_hps_io_emac1_inst_RX_CLK ( HPS_ENET_RX_CLK),      //                               .hps_io_emac1_inst_RX_CLK
    .hps_0_hps_io_hps_io_emac1_inst_RXD1   ( HPS_ENET_RX_DATA[1] ), //                               .hps_io_emac1_inst_RXD1
    .hps_0_hps_io_hps_io_emac1_inst_RXD2   ( HPS_ENET_RX_DATA[2] ), //                               .hps_io_emac1_inst_RXD2
    .hps_0_hps_io_hps_io_emac1_inst_RXD3   ( HPS_ENET_RX_DATA[3] ), //                               .hps_io_emac1_inst_RXD3
    
    .hps_0_hps_io_hps_io_qspi_inst_IO0     ( HPS_FLASH_DATA[0]    ),//                               .hps_io_qspi_inst_IO0
    .hps_0_hps_io_hps_io_qspi_inst_IO1     ( HPS_FLASH_DATA[1]    ),//                               .hps_io_qspi_inst_IO1
    .hps_0_hps_io_hps_io_qspi_inst_IO2     ( HPS_FLASH_DATA[2]    ),//                               .hps_io_qspi_inst_IO2
    .hps_0_hps_io_hps_io_qspi_inst_IO3     ( HPS_FLASH_DATA[3]    ),//                               .hps_io_qspi_inst_IO3
    .hps_0_hps_io_hps_io_qspi_inst_SS0     ( HPS_FLASH_NCSO    ),   //                               .hps_io_qspi_inst_SS0
    .hps_0_hps_io_hps_io_qspi_inst_CLK     ( HPS_FLASH_DCLK    ),   //                               .hps_io_qspi_inst_CLK
    
    .hps_0_hps_io_hps_io_sdio_inst_CMD     ( HPS_SD_CMD    ),       //                               .hps_io_sdio_inst_CMD
    .hps_0_hps_io_hps_io_sdio_inst_D0      ( HPS_SD_DATA[0]     ),  //                               .hps_io_sdio_inst_D0
    .hps_0_hps_io_hps_io_sdio_inst_D1      ( HPS_SD_DATA[1]     ),  //                               .hps_io_sdio_inst_D1
    .hps_0_hps_io_hps_io_sdio_inst_CLK     ( HPS_SD_CLK   ),        //                               .hps_io_sdio_inst_CLK
    .hps_0_hps_io_hps_io_sdio_inst_D2      ( HPS_SD_DATA[2]     ),  //                               .hps_io_sdio_inst_D2
    .hps_0_hps_io_hps_io_sdio_inst_D3      ( HPS_SD_DATA[3]     ),  //                               .hps_io_sdio_inst_D3

    .hps_0_hps_io_hps_io_usb1_inst_D0      ( HPS_USB_DATA[0]    ),  //                               .hps_io_usb1_inst_D0
    .hps_0_hps_io_hps_io_usb1_inst_D1      ( HPS_USB_DATA[1]    ),  //                               .hps_io_usb1_inst_D1
    .hps_0_hps_io_hps_io_usb1_inst_D2      ( HPS_USB_DATA[2]    ),  //                               .hps_io_usb1_inst_D2
    .hps_0_hps_io_hps_io_usb1_inst_D3      ( HPS_USB_DATA[3]    ),  //                               .hps_io_usb1_inst_D3
    .hps_0_hps_io_hps_io_usb1_inst_D4      ( HPS_USB_DATA[4]    ),  //                               .hps_io_usb1_inst_D4
    .hps_0_hps_io_hps_io_usb1_inst_D5      ( HPS_USB_DATA[5]    ),  //                               .hps_io_usb1_inst_D5
    .hps_0_hps_io_hps_io_usb1_inst_D6      ( HPS_USB_DATA[6]    ),  //                               .hps_io_usb1_inst_D6
    .hps_0_hps_io_hps_io_usb1_inst_D7      ( HPS_USB_DATA[7]    ),  //                               .hps_io_usb1_inst_D7
    .hps_0_hps_io_hps_io_usb1_inst_CLK     ( HPS_USB_CLKOUT    ),   //                               .hps_io_usb1_inst_CLK
    .hps_0_hps_io_hps_io_usb1_inst_STP     ( HPS_USB_STP    ),      //                               .hps_io_usb1_inst_STP
    .hps_0_hps_io_hps_io_usb1_inst_DIR     ( HPS_USB_DIR    ),      //                               .hps_io_usb1_inst_DIR
    .hps_0_hps_io_hps_io_usb1_inst_NXT     ( HPS_USB_NXT    ),      //                               .hps_io_usb1_inst_NXT

    .hps_0_hps_io_hps_io_spim1_inst_CLK    ( HPS_SPIM_CLK   ),      //                               .hps_io_spim1_inst_CLK
    .hps_0_hps_io_hps_io_spim1_inst_MOSI   ( HPS_SPIM_MOSI ),       //                               .hps_io_spim1_inst_MOSI
    .hps_0_hps_io_hps_io_spim1_inst_MISO   ( HPS_SPIM_MISO ),       //                               .hps_io_spim1_inst_MISO
    .hps_0_hps_io_hps_io_spim1_inst_SS0    ( HPS_SPIM_SS ),         //                               .hps_io_spim1_inst_SS0

    .hps_0_hps_io_hps_io_uart0_inst_RX     ( HPS_UART_RX    ),      //                               .hps_io_uart0_inst_RX
    .hps_0_hps_io_hps_io_uart0_inst_TX     ( HPS_UART_TX    ),      //                               .hps_io_uart0_inst_TX
	
    .hps_0_hps_io_hps_io_i2c0_inst_SDA     ( HPS_I2C1_SDAT    ),    //                               .hps_io_i2c0_inst_SDA
    .hps_0_hps_io_hps_io_i2c0_inst_SCL     ( HPS_I2C1_SCLK    ),    //                               .hps_io_i2c0_inst_SCL
	
    .hps_0_hps_io_hps_io_i2c1_inst_SDA     ( HPS_I2C2_SDAT    ),    //                               .hps_io_i2c1_inst_SDA
    .hps_0_hps_io_hps_io_i2c1_inst_SCL     ( HPS_I2C2_SCLK    ),    //                               .hps_io_i2c1_inst_SCL
    
    .hps_0_hps_io_hps_io_gpio_inst_GPIO09  ( HPS_CONV_USB_N),       //                               .hps_io_gpio_inst_GPIO09
    .hps_0_hps_io_hps_io_gpio_inst_GPIO35  ( HPS_ENET_INT_N),       //                               .hps_io_gpio_inst_GPIO35
    .hps_0_hps_io_hps_io_gpio_inst_GPIO40  ( HPS_LTC_GPIO),         //                               .hps_io_gpio_inst_GPIO40
    .hps_0_hps_io_hps_io_gpio_inst_GPIO48  ( HPS_I2C_CONTROL),      //                               .hps_io_gpio_inst_GPIO48
    .hps_0_hps_io_hps_io_gpio_inst_GPIO53  ( HPS_LED),              //                               .hps_io_gpio_inst_GPIO53
    .hps_0_hps_io_hps_io_gpio_inst_GPIO54  ( HPS_KEY),              //                               .hps_io_gpio_inst_GPIO54
    .hps_0_hps_io_hps_io_gpio_inst_GPIO61  ( HPS_GSENSOR_INT),      //                               .hps_io_gpio_inst_GPIO61

    .hps_0_h2f_gp_gp_in                    (MORPHE_ASSINATURA),     //                   hps_0_h2f_gp.gp_in
    .hps_0_h2f_gp_gp_out                   (hps_gpo),               //                               .gp_out

    .hps_0_f2h_stm_hw_events_stm_hwevents  (stm_hw_events),         //        hps_0_f2h_stm_hw_events.stm_hwevents
    .hps_0_h2f_reset_reset_n               (hps_fpga_reset_n),      //                hps_0_h2f_reset.reset_n
    .hps_0_f2h_warm_reset_req_reset_n      (~hps_warm_reset),       //       hps_0_f2h_warm_reset_req.reset_n
    .hps_0_f2h_debug_reset_req_reset_n     (~hps_debug_reset),      //      hps_0_f2h_debug_reset_req.reset_n
    .hps_0_f2h_cold_reset_req_reset_n      (~hps_cold_reset),        //       hps_0_f2h_cold_reset_req.reset_n
	 
	 // --- FIR: PIOs e memorias ---
    .fir_start_export (fir_start),
    .fir_done_export  (fir_done),
	 .fir_n_taps_export (fir_n_taps),
    .fir_sw_export     ({SW[8:7], SW[9]}),

    .fir_x_address    (fir_x_address),
    .fir_x_clken      (fir_x_clken),
    .fir_x_chipselect (fir_x_chipselect),
    .fir_x_write      (fir_x_write),
    .fir_x_readdata   (fir_x_readdata),
    .fir_x_writedata  (fir_x_writedata),
    .fir_x_byteenable (fir_x_byteenable),

    .fir_h_address    (fir_h_address),
    .fir_h_clken      (fir_h_clken),
    .fir_h_chipselect (fir_h_chipselect),
    .fir_h_write      (fir_h_write),
    .fir_h_readdata   (fir_h_readdata),
    .fir_h_writedata  (fir_h_writedata),
    .fir_h_byteenable (fir_h_byteenable),

    .fir_y_address    (fir_y_address),
    .fir_y_clken      (fir_y_clken),
    .fir_y_chipselect (fir_y_chipselect),
    .fir_y_write      (fir_y_write),
    .fir_y_readdata   (fir_y_readdata),
    .fir_y_writedata  (fir_y_writedata),
    .fir_y_byteenable (fir_y_byteenable)
);

// Source/Probe megawizard instance
hps_reset hps_reset_inst (
    .source_clk (CLOCK_50),
    .source     (hps_reset_req)
);

altera_edge_detector pulse_cold_reset (
    .clk       (CLOCK_50),
    .rst_n     (hps_fpga_reset_n),
    .signal_in (hps_reset_req[0]),
    .pulse_out (hps_cold_reset)
);

defparam pulse_cold_reset.PULSE_EXT = 6;
defparam pulse_cold_reset.EDGE_TYPE = 1;
defparam pulse_cold_reset.IGNORE_RST_WHILE_BUSY = 1;

altera_edge_detector pulse_warm_reset (
    .clk       (CLOCK_50),
    .rst_n     (hps_fpga_reset_n),
    .signal_in (hps_reset_req[1]),
    .pulse_out (hps_warm_reset)
);

defparam pulse_warm_reset.PULSE_EXT = 2;
defparam pulse_warm_reset.EDGE_TYPE = 1;
defparam pulse_warm_reset.IGNORE_RST_WHILE_BUSY = 1;

altera_edge_detector pulse_debug_reset (
    .clk       (CLOCK_50),
    .rst_n     (hps_fpga_reset_n),
    .signal_in (hps_reset_req[2]),
    .pulse_out (hps_debug_reset)
);

defparam pulse_debug_reset.PULSE_EXT = 32;
defparam pulse_debug_reset.EDGE_TYPE = 1;
defparam pulse_debug_reset.IGNORE_RST_WHILE_BUSY = 1;

fir #(
    .DATA_WIDTH  (FIR_DATA_WIDTH),
    .ADDR_N_BITS (FIR_ADDR_WIDTH),
    .N_SAMPLES   (FIR_N_SAMPLES),
    .N_TAPS      (FIR_N_TAPS)
) fir_inst (
    .clk               (CLOCK_50),
    .reset_n           (hps_fpga_reset_n),

    // Controle HPS
    .start             (fir_start),
    .n_taps            (fir_n_taps),
    .done              (fir_done),

    // Memoria das amostras X
    .x_sram_readdata   (fir_x_readdata),
    .x_sram_address    (fir_x_address),
    .x_sram_chipselect (fir_x_chipselect),
    .x_sram_clken      (fir_x_clken),
    .x_sram_write      (fir_x_write),

    // Memoria dos coeficientes H
    .h_sram_readdata   (fir_h_readdata),
    .h_sram_address    (fir_h_address),
    .h_sram_chipselect (fir_h_chipselect),
    .h_sram_clken      (fir_h_clken),
    .h_sram_write      (fir_h_write),

    // Memoria de saida Y
    .y_sram_address    (fir_y_address),
    .y_sram_wdata      (fir_y_writedata),
    .y_sram_chipselect (fir_y_chipselect),
    .y_sram_clken      (fir_y_clken),
    .y_sram_write      (fir_y_write)
);

// --- Controle do painel: SW[9] -> HEX5..HEX3 (On/OFF), SW[8:7] -> HEX0 (r/H/b/h) ---
controle_painel u_controle_painel (
    .SW   (SW),
    .HEX5 (HEX5),
    .HEX4 (HEX4),
    .HEX3 (HEX3),
    .HEX2 (HEX2),
    .HEX1 (HEX1),
    .HEX0 (HEX0)
);

endmodule

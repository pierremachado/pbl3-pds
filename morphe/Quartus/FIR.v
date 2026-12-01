module fir #(
    parameter DATA_WIDTH = 32,
    parameter ADDR_N_BITS = 10,
    parameter N_SAMPLES = 1024,
    parameter N_TAPS = 32
)(
    input wire clk,
    input wire reset_n,

	// Controle HPS
    input wire start,
    input wire [ADDR_N_BITS-1:0] n_taps,
    output reg done,
	 
    // Memoria das amostras X
    input wire [DATA_WIDTH-1:0] x_sram_readdata,
    output wire [ADDR_N_BITS-1:0] x_sram_address,
    output wire x_sram_chipselect,
    output wire x_sram_clken,
    output wire x_sram_write,

    // Memoria dos coeficientes H
    input wire [DATA_WIDTH-1:0] h_sram_readdata,
    output wire [ADDR_N_BITS-1:0] h_sram_address,
    output wire h_sram_chipselect,
    output wire h_sram_clken,
    output wire h_sram_write,

    // Memoria de saida Y
    output wire [ADDR_N_BITS-1:0] y_sram_address,
    output wire [DATA_WIDTH-1:0] y_sram_wdata,
    output wire y_sram_chipselect,
    output wire y_sram_clken,
    output wire y_sram_write
);

    // =====================================================
    // REGISTRADORES
    // =====================================================

    reg [3:0] state;

    localparam IDLE       = 4'd0;
    localparam TAP_CHECK  = 4'd1;
    localparam READ       = 4'd2;
    localparam WAIT_READ  = 4'd3;
    localparam MAC        = 4'd4;
    localparam NEXT       = 4'd5;
    localparam WRITE      = 4'd6;
    localparam WAIT_WRITE = 4'd7;
    localparam DONE       = 4'd8;

    // Indice da amostra de saida
    reg [ADDR_N_BITS-1:0] sample_index;

    // Indice do coeficiente
    reg [ADDR_N_BITS:0] tap_index;

    // Acumulador de 80 bits
    reg signed [79:0] accumulator;

    // Dados lidos das memorias
    wire signed [31:0] x_data;
    wire signed [31:0] h_data;

    // Resultado da multiplicacao
    wire signed [63:0] product;

    // Controle dos leitores
    reg rd_start;

    wire x_done;
    wire h_done;

    // Controle do escritor
    reg wr_start;
    reg [31:0] wr_data;

    wire wr_done;

    // =====================================================
    // ENDERECOS DAS MEMORIAS
    // =====================================================

    wire [ADDR_N_BITS-1:0] x_address;

    assign x_address =
        sample_index - tap_index[ADDR_N_BITS-1:0];

    // =====================================================
    // MULTIPLICADOR
    // =====================================================

    assign product =
        $signed({{32{x_data[31]}}, x_data}) *
        $signed({{32{h_data[31]}}, h_data});

    // =====================================================
    // ACUMULADOR
    // =====================================================

    wire signed [79:0] product_extended;

    assign product_extended =
        {{16{product[63]}}, product};

    // =====================================================
    // SATURACAO Q15.16
    // =====================================================

    function signed [31:0] saturate_q1516;

        input signed [79:0] value;

        reg signed [79:0] shifted;

        begin

            // Retira 16 bits fracionarios
            shifted = value >>> 16;

            if (shifted > 80'sd2147483647)
                saturate_q1516 = 32'sh7FFFFFFF;

            else if (shifted < -80'sd2147483648)
                saturate_q1516 = 32'sh80000000;

            else
                saturate_q1516 = shifted[31:0];

        end

    endfunction

    // =====================================================
    // CONTROLADOR DE LEITURA X
    // =====================================================

    memory_read_controller #(
        .DATA_WIDTH(DATA_WIDTH),
        .MEM_ADDRESS_N_BITS(ADDR_N_BITS)
    ) u_read_x (

        .clk(clk),
        .reset_n(reset_n),

        .start_read(rd_start),

        .sram_readdata(x_sram_readdata),

        .data_addr(x_address),

        .mem_write(x_sram_write),

        .data_out(x_data),

        .mem_address(x_sram_address),

        .read_done(x_done),

        .clken(x_sram_clken),

        .chipselect(x_sram_chipselect)

    );

    // =====================================================
    // CONTROLADOR DE LEITURA H
    // =====================================================

    memory_read_controller #(
        .DATA_WIDTH(DATA_WIDTH),
        .MEM_ADDRESS_N_BITS(ADDR_N_BITS)
    ) u_read_h (

        .clk(clk),
        .reset_n(reset_n),

        .start_read(rd_start),

        .sram_readdata(h_sram_readdata),

        .data_addr(tap_index[ADDR_N_BITS-1:0]),

        .mem_write(h_sram_write),

        .data_out(h_data),

        .mem_address(h_sram_address),

        .read_done(h_done),

        .clken(h_sram_clken),

        .chipselect(h_sram_chipselect)

    );

    // =====================================================
    // CONTROLADOR DE ESCRITA Y
    // =====================================================

    memory_write_controller #(
        .DATA_WIDTH(DATA_WIDTH),
        .MEM_ADDRESS_N_BITS(ADDR_N_BITS)
    ) u_write_y (

        .clk(clk),
        .reset_n(reset_n),

        .start_write(wr_start),

        .data_in_addr(sample_index),

        .data_in(wr_data),

        .write_done(wr_done),

        .mem_address(y_sram_address),

        .mem_wdata(y_sram_wdata),

        .mem_write(y_sram_write),

        .clken(y_sram_clken),

        .chipselect(y_sram_chipselect)

    );

    // =====================================================
    // MAQUINA DE ESTADOS
    // =====================================================

    always @(posedge clk or negedge reset_n) begin

        if (!reset_n) begin

            state <= IDLE;

            sample_index <= 0;
            tap_index <= 0;

            accumulator <= 0;

            rd_start <= 0;
            wr_start <= 0;

            wr_data <= 0;

            done <= 0;

        end

        else begin

            // Pulsos de controle
            rd_start <= 0;
            wr_start <= 0;

            case (state)

                // -----------------------------------------
                // IDLE
                // -----------------------------------------

                IDLE: begin

                    done <= 0;

                    if (start) begin

                        sample_index <= 0;
                        tap_index <= 0;

                        accumulator <= 0;

                        state <= TAP_CHECK;

                    end

                end

                // -----------------------------------------
                // VERIFICA COEFICIENTE
                // -----------------------------------------

                TAP_CHECK: begin

                    if (tap_index >= {1'b0, n_taps}) begin

                        state <= WRITE;

                    end

                    else if (sample_index >= tap_index) begin

                        state <= READ;

                    end

                    else begin

                        // Amostras anteriores a x[0]
                        // sao consideradas zero

                        state <= NEXT;

                    end

                end

                // -----------------------------------------
                // SOLICITA LEITURA
                // -----------------------------------------

                READ: begin

                    rd_start <= 1;

                    state <= WAIT_READ;

                end

                // -----------------------------------------
                // AGUARDA LEITURAS
                // -----------------------------------------

                WAIT_READ: begin

                    if (x_done && h_done) begin

                        state <= MAC;

                    end

                end

                // -----------------------------------------
                // MULTIPLICACAO E ACUMULACAO
                // -----------------------------------------

                MAC: begin

                    accumulator <=
                        accumulator + product_extended;

                    state <= NEXT;

                end

                // -----------------------------------------
                // PROXIMO COEFICIENTE
                // -----------------------------------------

                NEXT: begin

                    tap_index <= tap_index + 1'b1;

                    state <= TAP_CHECK;

                end

                // -----------------------------------------
                // SOLICITA ESCRITA
                // -----------------------------------------

                WRITE: begin

                    wr_data <= saturate_q1516(accumulator);

                    wr_start <= 1;

                    state <= WAIT_WRITE;

                end

                // -----------------------------------------
                // AGUARDA ESCRITA
                // -----------------------------------------

                WAIT_WRITE: begin

                    if (wr_done) begin

                        if (sample_index == N_SAMPLES - 1) begin

                            state <= DONE;

                        end

                        else begin

                            sample_index <= sample_index + 1'b1;

                            tap_index <= 0;

                            accumulator <= 0;

                            state <= TAP_CHECK;

                        end

                    end

                end

                // -----------------------------------------
                // FINALIZACAO
                // -----------------------------------------

                DONE: begin

                    done <= 1;

                    if (!start) begin

                        state <= IDLE;

                    end

                end

                default: begin

                    state <= IDLE;

                end

            endcase

        end

    end

endmodule

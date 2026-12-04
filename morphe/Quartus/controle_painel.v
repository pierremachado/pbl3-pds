module controle_painel (
    input  wire [9:0] SW,    // Switches da DE1-SoC: SW[9]=On/Off, SW[8:7]=Janela
    output reg  [6:0] HEX5,  // On/OFF - 1a letra ('O')
    output reg  [6:0] HEX4,  // On/OFF - 2a letra ('n' ou 'F')
    output reg  [6:0] HEX3,  // On/OFF - 3a letra (apagado ou 'F')
    output wire [6:0] HEX2,  // Separacao (apagado)
    output wire [6:0] HEX1,  // Separacao (apagado)
    output reg  [6:0] HEX0   // Janela selecionada ('r', 'H', 'b', 'h') ou apagado em OFF
);

    // Parametros de caracteres customizados (ativo baixo: 0 acende)
    //                             gfe_dcba
    localparam [6:0] SEG_OFF    = 7'b111_1111; // Display apagado (7'h7F)
    localparam [6:0] CHAR_O     = 7'b100_0000; // 'O' (a,b,c,d,e,f)
    localparam [6:0] CHAR_N     = 7'b010_1011; // 'n' (c,e,g)
    localparam [6:0] CHAR_F     = 7'b000_1110; // 'F' (a,e,f,g)
    localparam [6:0] CHAR_R     = 7'b010_1111; // 'r' (e,g)       - Retangular
    localparam [6:0] CHAR_H_UP  = 7'b000_1001; // 'H' (b,c,e,f,g) - Hamming
    localparam [6:0] CHAR_B     = 7'b000_0011; // 'b' (c,d,e,f,g) - Blackman
    localparam [6:0] CHAR_H_LOW = 7'b000_1011; // 'h' (c,e,f,g)   - Hanning

    assign HEX2 = SEG_OFF;
    assign HEX1 = SEG_OFF;

    // Logica comportamental combinacional (esquerda -> direita: HEX5..HEX0)
    always @(*) begin
        if (SW[9] == 1'b1) begin
            // 1. Filtro LIGADO: exibe "On " nos tres primeiros displays (HEX5..HEX3)
            HEX5 = CHAR_O;
            HEX4 = CHAR_N;
            HEX3 = SEG_OFF;

            // 2. Selecao da janela via SW[8:7] no ultimo display (HEX0)
            case (SW[8:7])
                2'b00:   HEX0 = CHAR_R;     // 'r' - Janela Retangular
                2'b01:   HEX0 = CHAR_H_UP;  // 'H' - Janela Hamming
                2'b10:   HEX0 = CHAR_B;     // 'b' - Janela Blackman
                2'b11:   HEX0 = CHAR_H_LOW; // 'h' - Janela Hanning
                default: HEX0 = SEG_OFF;
            endcase
        end else begin
            // Filtro DESLIGADO: exibe "OFF" em HEX5..HEX3 e apaga HEX0
            HEX5 = CHAR_O;
            HEX4 = CHAR_F;
            HEX3 = CHAR_F;
            HEX0 = SEG_OFF;
        end
    end

endmodule

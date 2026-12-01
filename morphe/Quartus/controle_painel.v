module controle_painel (
    input  wire [9:0] SW,    // Switches da DE1-SoC
    output reg  [6:0] HEX0,  // Status On/Off
    output reg  [6:0] HEX1   // Janela Selecionada
);

    // Parâmetros de caracteres customizados (ativo baixo: 0 acende)
    localparam [6:0] SEG_OFF = 7'b111_1111; // Display apagado (7'h7F)
    localparam [6:0] CHAR_O  = 7'b100_0000; // 'O'
    localparam [6:0] CHAR_N  = 7'b010_1011; // 'n'
    localparam [6:0] CHAR_F  = 7'b000_1110; // 'F'
    localparam [6:0] CHAR_H  = 7'b000_1001; // 'H' (Hamming/Hanning)
    localparam [6:0] CHAR_B  = 7'b000_0011; // 'b' (Blackman)
    localparam [6:0] CHAR_R  = 7'b010_1111; // 'r' (Retangular)

    // Lógica comportamental combinacional
    always @(*) begin
        // 1. Controle do HEX0 com SW[0] (On/Off)
        if (SW[0] == 1'b1) begin
            HEX0 = CHAR_N; // Exibe 'n' (de On)
        end else begin
            HEX0 = CHAR_F; // Exibe 'F' (de Off)
        end

        // 2. Controle do HEX1 com SW[2:1] (Seleção da Janela)
        case (SW[2:1])
            2'b00:   HEX1 = CHAR_R;  // Janela Retangular
            2'b01:   HEX1 = CHAR_H;  // Janela Hanning / Hamming
            2'b10:   HEX1 = CHAR_B;  // Janela Blackman
            default: HEX1 = SEG_OFF; // Desligado
        endcase
    end

endmodule
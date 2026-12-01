module hex_to_7seg (
    input  wire [3:0] digito,
    output reg  [6:0] seg
);

    // Decodificador hexadecimal para display de 7 segmentos (ativo baixo: 0 acende)
    always @(*) begin
        case (digito)
            //              gfe_dcba
            4'h0:    seg = 7'b100_0000; // 0x40 -> acende a,b,c,d,e,f
            4'h1:    seg = 7'b111_1001; // 0x79 -> acende b,c
            4'h2:    seg = 7'b010_0100; // 0x24 -> acende a,b,d,e,g
            4'h3:    seg = 7'b011_0000; // 0x30 -> acende a,b,c,d,g
            4'h4:    seg = 7'b001_1001; // 0x19 -> acende b,c,f,g
            4'h5:    seg = 7'b001_0010; // 0x12 -> acende a,c,d,f,g
            4'h6:    seg = 7'b000_0010; // 0x02 -> acende a,c,d,e,f,g
            4'h7:    seg = 7'b111_1000; // 0x78 -> acende a,b,c
            4'h8:    seg = 7'b000_0000; // 0x00 -> acende todos
            4'h9:    seg = 7'b001_0000; // 0x10 -> acende a,b,c,d,f,g
            4'hA:    seg = 7'b000_1000; // 0x08 -> 'A'
            4'hB:    seg = 7'b000_0011; // 0x03 -> 'b'
            4'hC:    seg = 7'b100_0110; // 0x46 -> 'C'
            4'hD:    seg = 7'b010_0001; // 0x21 -> 'd'
            4'hE:    seg = 7'b000_0110; // 0x06 -> 'E'
            4'hF:    seg = 7'b000_1110; // 0x0E -> 'F'
            default: seg = 7'b111_1111; // Apagado (7'h7F)
        endcase
    end

endmodule
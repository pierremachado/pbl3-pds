# Filtragem FIR por Janelamento na DE1-SoC

**TEC513 · Processamento Digital de Sinais · UEFS · Problema 03**

Repositório com implementações em Verilog, C e Python desenvolvidas para o Problema 3 da disciplina **MI - Processamento Digital de Sinais** (UEFS), utilizando a plataforma FPGA **Terasic DE1-SoC** e a base do projeto **morphe** para filtragem digital de áudio (FIR).

---

## Estrutura do Repositório

* `assets/` — Áudios de entrada utilizados nos testes (ex.: `SinalRuidoso.wav`).
* `docs/` — Documentação de apoio e datasheets (`DE1-SoC_User_manual.pdf`).
* `morphe/` — Códigos em C, Quartus/Verilog, scripts de deploy e interface Python para integração HPS-FPGA.
* `outputs/` — Sinais de áudio processados e filtrados.
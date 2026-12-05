# Comparativo Consolidado — Filtro FIR (DE1-SoC · Q15.16 vs float64)

| Janela | Taps (N) | Atraso grupo | FPGA×Q15.16 | Máx erro (float64) | RMSE (float64) | SQNR (dB) | Máx erro h[k] | Saturações | Atenuação ruído (dB) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Retangular** | 127 | 63 am. (1.43 ms) | 0 LSB | `1.637e-03` | `2.281e-05` | **72.55** | `7.628e-06` | 0 | **27.15** |
| **Hamming** | 253 | 126 am. (2.86 ms) | 0 LSB | `2.019e-03` | `3.320e-05` | **69.17** | `7.617e-06` | 0 | **64.16** |
| **Hanning** | 253 | 126 am. (2.86 ms) | 0 LSB | `1.932e-03` | `3.248e-05` | **69.36** | `7.476e-06` | 0 | **53.36** |
| **Blackman** | 379 | 189 am. (4.29 ms) | 0 LSB | `1.980e-03` | `3.719e-05` | **68.20** | `7.585e-06` | 0 | **75.80** |

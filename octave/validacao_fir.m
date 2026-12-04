% validacao_fir.m — Validação numérica do Filtro FIR por Janelamento (GNU Octave / MATLAB)
%
% Reproduz os coeficientes do filtro FIR passa-baixas por janelamento
% (Retangular, Hamming, Hanning e Blackman), quantização Q15.16 (32 bits com sinal),
% análise de resposta em frequência |H(f)| e comparação numérica no tempo e na
% frequência contra as saídas geradas na FPGA DE1-SoC (.mrph e .wav).
%
% Sem dependência de pacotes externos (roda direto no GNU Octave puro).
%
% Uso (terminal):
%   octave-cli octave/validacao_fir.m
% Uso (GUI do Octave):
%   run('octave/validacao_fir.m')

clear; clc; close all;

% =========================================================================
% Funções auxiliares (definidas antes do uso para compatibilidade com
% scripts no GNU Octave)
% =========================================================================

function y = round_half_away(v)
    % Espelha llround() do C (arredondamento metade para longe de zero)
    y = sign(v) .* floor(abs(v) + 0.5);
end

function [h_norm, h_q_int] = projetar_fir_janela(tipo, N, fc, fs, q_scale, q_min, q_max)
    wc = 2.0 * pi * fc / fs;
    alpha = (N - 1) / 2.0;
    n = (0:(N-1))';
    m = n - alpha;

    hd = zeros(N, 1);
    zero_mask = abs(m) < 1e-12;
    hd(zero_mask)  = wc / pi;
    hd(~zero_mask) = sin(wc * m(~zero_mask)) ./ (pi * m(~zero_mask));

    if tipo == 1
        w = 0.54 - 0.46 * cos(2.0 * pi * n / (N - 1));
    elseif tipo == 2
        w = 0.42 - 0.50 * cos(2.0 * pi * n / (N - 1)) ...
                 + 0.08 * cos(4.0 * pi * n / (N - 1));
    elseif tipo == 3
        w = 0.50 - 0.50 * cos(2.0 * pi * n / (N - 1));
    else
        w = ones(N, 1);
    end

    h = hd .* w;
    h_norm = h / sum(h);
    h_q_int = min(max(round_half_away(h_norm * q_scale), q_min), q_max);
end

function vals = ler_secao_mrph(path, sec_name)
    % Lê os valores numéricos (2a coluna) de uma seção real de um bundle .mrph
    fid = fopen(path, 'r');
    if fid < 0
        vals = [];
        return;
    end
    alvo = ['## section: ' sec_name];
    in_sec = false;
    buf = [];
    while ~feof(fid)
        pos_before = ftell(fid);
        line = fgetl(fid);
        if ~ischar(line), break; end
        t = strtrim(line);
        if isempty(t), continue; end
        if strncmp(t, '## section:', 11)
            if in_sec
                break;
            end
            in_sec = strcmp(t, alvo);
            continue;
        end
        if in_sec && t(1) ~= '#'
            fseek(fid, pos_before, 'bof');
            dados = textscan(fid, '%f %f', 'CommentStyle', '#');
            buf = dados{2};
            break;
        end
    end
    fclose(fid);
    vals = double(buf(:));
end

% =========================================================================
% Programa principal
% =========================================================================

script_dir = fileparts(mfilename('fullpath'));
if isempty(script_dir)
    script_dir = pwd();
end
repo_root = fileparts(script_dir);

wav_in_path = fullfile(repo_root, 'assets', 'SinalRuidoso.wav');
out_dir     = fullfile(repo_root, 'outputs', 'octave');
if ~exist(out_dir, 'dir')
    mkdir(out_dir);
end

% 1. Leitura do áudio de entrada
[x, fs] = audioread(wav_in_path);
x = double(x(:, 1));  % vetor coluna mono em double
N_sig = length(x);

fc = 3350.0;          % Frequência de corte (Hz)
Q_SCALE = 65536.0;    % 2^16 (formato Q15.16)
Q_MIN   = -2147483648;
Q_MAX   =  2147483647;

fprintf('=========================================================================\n');
fprintf('  VALIDACAO FIR POR JANELAMENTO — GNU OCTAVE (Q15.16 vs DOUBLE)\n');
fprintf('=========================================================================\n');
fprintf('Entrada: %s | fs = %.0f Hz | %d amostras (%.2f s)\n', ...
        wav_in_path, fs, N_sig, N_sig / fs);
fprintf('Faixa x[n]: [%.4f, %.4f] (margem Q15.16: [-32768, +32768))\n', min(x), max(x));
fprintf('Frequencia de corte: fc = %.1f Hz\n\n', fc);

% Definição das 4 janelas (espelha fir_gerar_coeficientes em C e fir_core.py)
casos = {
    'Retangular', 0, 127, 'retangular_3350.mrph', 'retangular_3350Hz.wav';
    'Hamming',    1, 253, 'hamming_3350.mrph',    'hamming_3350Hz.wav';
    'Hanning',    3, 253, 'hann_3350.mrph',       'hanning_3350Hz.wav';
    'Blackman',   2, 379, 'blackman_3350.mrph',   'blackman_3350Hz.wav';
};

% Quantização de x[n] para Q15.16
x_q = min(max(round_half_away(x * Q_SCALE), Q_MIN), Q_MAX);

% Espectro unilateral da entrada
freqs_sig = (0:floor(N_sig/2))' * (fs / N_sig);
X_fft = abs(fft(x));
X_mag = X_fft(1:length(freqs_sig)) / N_sig;
sb_mask_sig = (freqs_sig >= 4000.0);

N_fft_h = 16384;
freqs_h = (0:N_fft_h/2)' * (fs / N_fft_h);

fprintf('%-11s | %3s | %5s | %-10s | %-10s | %-10s | %8s | %8s\n', ...
        'Janela', 'N', 'Delay', 'max|dh|', 'FPGAxQ15', 'RMSE(dbl)', 'SQNR(dB)', 'Aten(dB)');
fprintf('--------------------------------------------------------------------------\n');

H_q_db_all    = zeros(length(freqs_h), size(casos, 1));
H_flt_db_all  = zeros(length(freqs_h), size(casos, 1));
Y_fpga_db_all = zeros(length(freqs_sig), size(casos, 1));
nomes_legenda = cell(size(casos, 1), 1);

for c = 1:size(casos, 1)
    nome      = casos{c, 1};
    tipo      = casos{c, 2};
    N_taps    = casos{c, 3};
    mrph_file = fullfile(repo_root, 'outputs', 'mrph', casos{c, 4});
    wav_file  = fullfile(repo_root, 'outputs', 'wav',  casos{c, 5});

    % 2. Projeto do filtro FIR por janelamento (sinc * janela, ganho DC = 1)
    [h_flt, h_q_int] = projetar_fir_janela(tipo, N_taps, fc, fs, Q_SCALE, Q_MIN, Q_MAX);
    h_q = h_q_int / Q_SCALE;
    max_dh = max(abs(h_q - h_flt));

    % 3. Referência em ponto flutuante (double) e modelo exato do FIR.v (Q15.16)
    y_flt_full = conv(x, h_flt);
    y_flt = y_flt_full(1:N_sig);

    % Convolução exata em Q15.16: acumulador + shift aritmético >>> 16 (floor)
    acc = conv(x_q, h_q_int);
    acc = acc(1:N_sig);
    y_q_model_int = min(max(floor(acc / Q_SCALE), Q_MIN), Q_MAX);
    y_q_model = y_q_model_int / Q_SCALE;

    % 4. Leitura da saída real da FPGA (prioriza .mrph sem clipping; fallback .wav)
    fonte_fpga = 'mod';
    y_fpga = y_q_model;
    if exist(mrph_file, 'file')
        y_mrph = ler_secao_mrph(mrph_file, 'y');
        if length(y_mrph) == N_sig
            y_fpga = y_mrph;
            fonte_fpga = 'mrph';
        end
    elseif exist(wav_file, 'file')
        [y_w, ~] = audioread(wav_file);
        if length(y_w) == N_sig
            y_fpga = double(y_w(:, 1));
            fonte_fpga = 'wav';
        end
    end

    % Comparação FPGA vs modelo Q15.16 (LSB)
    y_fpga_int = round_half_away(y_fpga * Q_SCALE);
    max_lsb = max(abs(y_fpga_int - y_q_model_int));

    % Comparação FPGA (Q15.16) vs Referência em ponto flutuante (double)
    err_flt = y_fpga - y_flt;
    rmse_flt = sqrt(mean(err_flt .^ 2));
    sqnr_db = 10.0 * log10(sum(y_flt .^ 2) / sum(err_flt .^ 2));

    % Espectro da saída FPGA e atenuação do ruído (> 4 kHz)
    Y_fft = abs(fft(y_fpga));
    Y_mag = Y_fft(1:length(freqs_sig)) / N_sig;
    atten_db = 10.0 * log10(sum(X_mag(sb_mask_sig) .^ 2) / sum(Y_mag(sb_mask_sig) .^ 2));

    % Resposta em frequência H(f): double vs Q15.16
    H_flt = abs(fft(h_flt, N_fft_h));
    H_q   = abs(fft(h_q,   N_fft_h));
    H_flt_db_all(:, c)  = 20.0 * log10(H_flt(1:length(freqs_h)) + 1e-12);
    H_q_db_all(:, c)    = 20.0 * log10(H_q(1:length(freqs_h))   + 1e-12);
    Y_fpga_db_all(:, c) = 20.0 * log10(Y_mag + 1e-12);

    delay_am = (N_taps - 1) / 2;
    nomes_legenda{c} = sprintf('%s (N=%d, aten=%.1f dB)', nome, N_taps, atten_db);

    fprintf('%-11s | %3d | %5.0f | %10.3e | %2d LSB (%s) | %10.3e | %8.2f | %8.2f\n', ...
            nome, N_taps, delay_am, max_dh, max_lsb, fonte_fpga(1), ...
            rmse_flt, sqnr_db, atten_db);
end
fprintf('--------------------------------------------------------------------------\n');
fprintf('Legenda FPGAxQ15: (m)=bundle .mrph da FPGA, (w)=.wav da FPGA\n');

% 5. Geração dos gráficos de validação no GNU Octave
cores = {[0.15 0.39 0.92], [0.09 0.64 0.29], [0.92 0.35 0.05], [0.58 0.20 0.92]};

% Figura 1: Resposta em frequência |H_q15.16(f)| + Zoom na banda de transição
f1 = figure('visible', 'off', 'position', [100 100 1050 680]);
subplot(2, 1, 1); hold on; grid on;
for c = 1:size(casos, 1)
    plot(freqs_h, H_q_db_all(:, c), 'color', cores{c}, 'linewidth', 1.2);
end
plot([fc fc], [-120 5], 'k--', 'linewidth', 1.0);
ylim([-120 5]); xlim([0 fs/2]);
title('GNU Octave - Resposta em Frequencia |H_{Q15.16}(f)| das 4 Janelas');
ylabel('Magnitude (dB)');
legend([casos(:, 1); {sprintf('fc = %.0f Hz', fc)}], 'location', 'northeast');

subplot(2, 1, 2); hold on; grid on;
for c = 1:size(casos, 1)
    plot(freqs_h, H_q_db_all(:, c), 'color', cores{c}, 'linewidth', 1.3);
end
plot([fc fc], [-100 5], 'k--', 'linewidth', 1.0);
ylim([-100 5]); xlim([2000 5500]);
title('Zoom na Banda de Transicao (2000 - 5500 Hz)');
xlabel('Frequencia (Hz)'); ylabel('Magnitude (dB)');
legend([casos(:, 1); {sprintf('fc = %.0f Hz', fc)}], 'location', 'northeast');

fig1_path = fullfile(out_dir, 'octave_resposta_H.png');
print(f1, fig1_path, '-dpng', '-r200');
close(f1);

% Figura 2: Comparação espectral das saídas da FPGA sobre SinalRuidoso.wav
f2 = figure('visible', 'off', 'position', [100 100 1050 520]);
hold on; grid on;
plot(freqs_sig, 20.0 * log10(X_mag + 1e-12), 'color', [0.65 0.70 0.78], 'linewidth', 0.6);
for c = 1:size(casos, 1)
    plot(freqs_sig, Y_fpga_db_all(:, c), 'color', cores{c}, 'linewidth', 0.9);
end
plot([fc fc], [-210 -40], 'k--', 'linewidth', 1.0);
xlim([0 fs/2]); ylim([-210 -40]);
title('GNU Octave - Comparacao Espectral: Entrada vs Saidas da FPGA (Q15.16)');
xlabel('Frequencia (Hz)'); ylabel('Magnitude (dB)');
legend([{'Entrada |X(f)|'}; nomes_legenda; {sprintf('fc = %.0f Hz', fc)}], 'location', 'northeast');

fig2_path = fullfile(out_dir, 'octave_espectro_validacao.png');
print(f2, fig2_path, '-dpng', '-r200');
close(f2);

fprintf('\nGraficos salvos em:\n  - %s\n  - %s\n', fig1_path, fig2_path);

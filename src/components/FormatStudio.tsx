import React, { useState, useEffect, useMemo } from 'react';
import {
  FileAudio, RefreshCw, Loader2, Play, FolderOpen, Copy, Check,
  ArrowRightLeft, AlertTriangle, ShieldCheck, Sparkles, Download,
  Search, Filter, Wrench, CheckSquare, Square, Disc, Activity, Volume2, Type
} from 'lucide-react';
import { PlayingTrackInfo } from './AudioPlayerBar';
import { ConfirmModal } from './ConfirmModal';

interface FormatStudioProps {
  mp3Path: string;
  seratoPath: string;
  isTauri: boolean;
  onAddLog: (msg: string) => void;
  onPlayTrack?: (track: PlayingTrackInfo) => void;
}

interface ExtensionSummary {
  extensao: string;
  quantidade: number;
  tamanho_bytes: number;
  tamanho_mb: number;
  tamanho_gb: number;
  percentual: number;
  padrao_mp3: boolean;
}

interface TrackFormatItem {
  caminho_absoluto: string;
  caminho_relativo: string;
  nome: string;
  pasta: string;
  extensao: string;
  extensao_original: string;
  tamanho_bytes: number;
  tamanho_mb: number;
  bitrate_kbps: number;
  sample_rate: number;
  duracao_seg: number;
  bpm: number | null;
  camelot: string;
  em_crates: string[];
  anomalias: string[];
}

interface ScanResult {
  sucesso: boolean;
  erro?: string;
  raiz: string;
  ffmpeg_disponivel: boolean;
  resumo_geral: {
    total_arquivos: number;
    total_mp3: number;
    total_nao_mp3: number;
    tamanho_total_mb: number;
    tamanho_total_gb: number;
    extensao_dominante: string;
    arquivos_em_crates: number;
    extensoes_maiusculas: number;
    espacos_duplos: number;
    caminhos_longos: number;
    sample_rate_atipico: number;
    sem_bpm: number;
    incompativeis_nome?: number;
  };
  resumo_extensoes: ExtensionSummary[];
  faixas: TrackFormatItem[];
}

const ANOMALY_LABELS: Record<string, { label: string; cls: string }> = {
  nao_mp3: { label: 'Não-MP3', cls: 'bg-amber-500/15 text-amber-300 border-amber-500/30' },
  extensao_maiuscula: { label: 'Ext. Maiúscula', cls: 'bg-sky-500/15 text-sky-300 border-sky-500/30' },
  espacos_duplos: { label: 'Espaços Duplos', cls: 'bg-purple-500/15 text-purple-300 border-purple-500/30' },
  caminho_longo: { label: 'Caminho Longo', cls: 'bg-rose-500/15 text-rose-300 border-rose-500/30' },
  sample_rate_atipico: { label: 'SR Atípico', cls: 'bg-orange-500/15 text-orange-300 border-orange-500/30' },
  sem_bpm: { label: 'Sem BPM', cls: 'bg-red-500/15 text-red-300 border-red-500/30' },
  nome_incompativel: { label: 'Nome Incompatível', cls: 'bg-pink-500/15 text-pink-300 border-pink-500/30' },
};

export const FormatStudio: React.FC<FormatStudioProps> = ({
  mp3Path,
  seratoPath,
  isTauri,
  onAddLog,
  onPlayTrack,
}) => {
  const [scanData, setScanData] = useState<ScanResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [converting, setConverting] = useState(false);
  const [normalizingCase, setNormalizingCase] = useState(false);
  const [progress, setProgress] = useState<{ processados: number; total: number; arquivo?: string } | null>(null);

  const [extFilter, setExtFilter] = useState<string>('all');
  const [anomalyFilter, setAnomalyFilter] = useState<string>('all');
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [selectedPaths, setSelectedPaths] = useState<Set<string>>(new Set());
  const [copiedPath, setCopiedPath] = useState<string | null>(null);
  const [pageSize, setPageSize] = useState<number>(150);

  const [bitrate, setBitrate] = useState<'320k' | '256k' | '192k'>('320k');
  const [sampleRate, setSampleRate] = useState<44100 | 48000>(44100);
  const [overwriteExisting, setOverwriteExisting] = useState(false);

  const [busyTool, setBusyTool] = useState<string | null>(null);
  const [fake320Map, setFake320Map] = useState<Record<string, { fake_320: boolean; motivo: string }>>({});
  const [vbrSet, setVbrSet] = useState<Set<string>>(new Set());
  const [gainMap, setGainMap] = useState<Record<string, { lufs: number; true_peak: number; gain_db: number }>>({});
  const [targetLufs, setTargetLufs] = useState<-9 | -11 | -14>(-9);
  const [gainMode, setGainMode] = useState<'tag' | 'audio'>('tag');
  const [stripAccents, setStripAccents] = useState(false);

  const [confirmState, setConfirmState] = useState<{
    open: boolean;
    title: string;
    message: string;
    detail?: string;
    onConfirm: () => void;
  }>({ open: false, title: '', message: '', onConfirm: () => {} });

  useEffect(() => {
    if (!isTauri) return;
    let unlisten: (() => void) | undefined;
    (async () => {
      try {
        const { listen } = await import('@tauri-apps/api/event');
        unlisten = await listen<string>('format-convert-progress', (ev) => {
          try {
            const msg = JSON.parse(ev.payload);
            if (msg.tipo === 'progresso') {
              setProgress({
                processados: msg.processados,
                total: msg.total,
                arquivo: msg.arquivo,
              });
            }
          } catch {
            /* ignorar linha inválida */
          }
        });
      } catch {
        /* ignore */
      }
    })();
    return () => {
      if (unlisten) unlisten();
    };
  }, [isTauri]);

  const runScan = async () => {
    if (!isTauri || !mp3Path) return;
    setLoading(true);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const raw = await invoke<string>('scan_library_extensions', {
        mp3Path,
        seratoPath: seratoPath || '',
      });
      const parsed: ScanResult = JSON.parse(raw);
      if (!parsed.sucesso) {
        onAddLog(`❌ Estúdio de Formatos: ${parsed.erro || 'Falha ao escanear biblioteca'}`);
        return;
      }
      setScanData(parsed);
      setSelectedPaths(new Set());
      const nextVbr = new Set<string>();
      const nextGain: Record<string, { lufs: number; true_peak: number; gain_db: number }> = {};
      const nextFake: Record<string, { fake_320: boolean; motivo: string }> = {};
      (parsed.faixas || []).forEach((f: any) => {
        if (f.is_vbr) nextVbr.add(f.caminho_absoluto);
        if (typeof f.lufs === 'number') {
          nextGain[f.caminho_absoluto] = {
            lufs: f.lufs,
            true_peak: Number(f.true_peak || 0),
            gain_db: Number((targetLufs - f.lufs).toFixed(2)),
          };
        }
        if (typeof f.fake_320 === 'boolean') {
          nextFake[f.caminho_absoluto] = {
            fake_320: f.fake_320,
            motivo: f.fake_320_motivo || '',
          };
        }
      });
      setVbrSet(nextVbr);
      setGainMap(nextGain);
      setFake320Map(nextFake);
      onAddLog(
        `📦 Extensões escaneadas: ${parsed.resumo_geral.total_arquivos} faixas (${parsed.resumo_geral.total_mp3} MP3, ${parsed.resumo_geral.total_nao_mp3} outros formatos).`
      );
    } catch (e) {
      onAddLog(`❌ Erro ao escanear extensões: ${e}`);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (isTauri && mp3Path && !scanData && !loading) {
      runScan();
    }
  }, [isTauri, mp3Path]);

  const filteredTracks = useMemo(() => {
    if (!scanData?.faixas) return [];
    const q = searchTerm.trim().toLowerCase();
    return scanData.faixas.filter((t) => {
      if (extFilter === 'non_mp3' && t.extensao === '.mp3') return false;
      if (extFilter !== 'all' && extFilter !== 'non_mp3' && t.extensao !== extFilter) return false;
      if (anomalyFilter === 'fake_320' && !fake320Map[t.caminho_absoluto]?.fake_320) return false;
      if (anomalyFilter === 'vbr' && !vbrSet.has(t.caminho_absoluto)) return false;
      if (
        anomalyFilter !== 'all' &&
        anomalyFilter !== 'fake_320' &&
        anomalyFilter !== 'vbr' &&
        !t.anomalias.includes(anomalyFilter)
      ) {
        return false;
      }
      if (q) {
        const hay = `${t.nome} ${t.caminho_absoluto} ${t.em_crates.join(' ')}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [scanData, extFilter, anomalyFilter, searchTerm, fake320Map, vbrSet]);

  const visibleTracks = useMemo(() => filteredTracks.slice(0, pageSize), [filteredTracks, pageSize]);

  const toggleSelect = (absPath: string) => {
    setSelectedPaths((prev) => {
      const next = new Set(prev);
      if (next.has(absPath)) next.delete(absPath);
      else next.add(absPath);
      return next;
    });
  };

  const selectAllFilteredNonMp3 = () => {
    const nonMp3 = filteredTracks.filter((t) => t.extensao !== '.mp3').map((t) => t.caminho_absoluto);
    setSelectedPaths(new Set(nonMp3));
  };

  const toggleSelectAllVisible = () => {
    const visPaths = visibleTracks.map((t) => t.caminho_absoluto);
    const allSelected = visPaths.length > 0 && visPaths.every((p) => selectedPaths.has(p));
    setSelectedPaths((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        visPaths.forEach((p) => next.delete(p));
      } else {
        visPaths.forEach((p) => next.add(p));
      }
      return next;
    });
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard?.writeText(text);
    setCopiedPath(text);
    setTimeout(() => setCopiedPath((c) => (c === text ? null : c)), 1500);
  };

  const exportPathsTxt = () => {
    if (filteredTracks.length === 0) return;
    const content = filteredTracks
      .map((t) => `${t.extensao}\t${t.tamanho_mb} MB\t${t.caminho_absoluto}`)
      .join('\n');
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `extensoes_caminhos_${new Date().toISOString().slice(0, 10)}.txt`;
    a.click();
    URL.revokeObjectURL(url);
    onAddLog(`📄 Lista com ${filteredTracks.length} caminhos absolutos exportada.`);
  };

  const executeConversion = async (targetPaths: string[], reencodeMp3 = false) => {
    if (!isTauri || targetPaths.length === 0) return;
    setConverting(true);
    setProgress({ processados: 0, total: targetPaths.length });
    onAddLog(`🔄 Iniciando conversão/reamostragem segura de ${targetPaths.length} faixa(s) para MP3 (${bitrate}, ${sampleRate} Hz)...`);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const raw = await invoke<string>('convert_tracks_to_mp3', {
        paths: targetPaths,
        bitrate,
        sampleRate,
        seratoPath: seratoPath || '',
        overwrite: overwriteExisting,
        reencodeMp3,
      });
      const res = JSON.parse(raw);
      if (res.sucesso) {
        onAddLog(
          `✅ Conversão concluída: ${res.convertidas} convertida(s), ${res.ignoradas} ignorada(s), ${res.erros} erro(s). Crates atualizadas: ${res.crates_atualizadas}. Originais em quarentena: ${res.quarentena_dir}`
        );
        await runScan();
      } else {
        onAddLog(`❌ Conversão MP3: ${res.erro || 'Erro desconhecido'}`);
      }
    } catch (e) {
      onAddLog(`❌ Erro na conversão MP3: ${e}`);
    } finally {
      setConverting(false);
      setProgress(null);
    }
  };

  const requestConvertSelected = () => {
    const allSelected = Array.from(selectedPaths);
    if (allSelected.length === 0) {
      onAddLog('⚠️ Selecione pelo menos uma faixa para converter ou reamostrar.');
      return;
    }
    const mp3Count = allSelected.filter((p) => p.toLowerCase().endsWith('.mp3')).length;
    const hasMp3 = mp3Count > 0;
    setConfirmState({
      open: true,
      title: `Converter / Reamostrar ${allSelected.length} faixa(s) para MP3?`,
      message: `As faixas selecionadas serão padronizadas via FFmpeg para MP3 (${bitrate} CBR, ${sampleRate} Hz, ID3v2.3)${
        hasMp3 ? ` — incluindo ${mp3Count} .mp3 para correção de Sample Rate / CBR` : ''
      }.`,
      detail:
        'Segurança: os arquivos originais são movidos para ~/.serato_quarentena_audio/format_studio (nunca apagados), tags/cues são preservados e as .crates do Serato são atualizadas automaticamente.',
      onConfirm: () => {
        setConfirmState((s) => ({ ...s, open: false }));
        executeConversion(allSelected, hasMp3);
      },
    });
  };

  const requestConvertAllNonMp3 = () => {
    if (!scanData) return;
    const allNonMp3 = scanData.faixas.filter((t) => t.extensao !== '.mp3').map((t) => t.caminho_absoluto);
    if (allNonMp3.length === 0) {
      onAddLog('✅ Toda a biblioteca já está padronizada em .mp3!');
      return;
    }
    setConfirmState({
      open: true,
      title: `Padronizar toda a biblioteca (${allNonMp3.length} faixas não-MP3)?`,
      message: `Todas as ${allNonMp3.length} faixas fora do padrão .mp3 serão convertidas para MP3 (${bitrate} CBR, ${sampleRate} Hz).`,
      detail:
        'Os arquivos originais vão para quarentena segura e todas as referências em .crate serão atualizadas para .mp3.',
      onConfirm: () => {
        setConfirmState((s) => ({ ...s, open: false }));
        executeConversion(allNonMp3);
      },
    });
  };

  const runNormalizeCase = async () => {
    if (!isTauri || !scanData) return;
    const targets = scanData.faixas
      .filter((t) => t.anomalias.includes('extensao_maiuscula'))
      .map((t) => t.caminho_absoluto);
    if (targets.length === 0) {
      onAddLog('✅ Nenhuma extensão em maiúsculo encontrada.');
      return;
    }
    setNormalizingCase(true);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const raw = await invoke<string>('normalize_extension_case', {
        paths: targets,
        seratoPath: seratoPath || '',
      });
      const res = JSON.parse(raw);
      onAddLog(`✨ Extensões padronizadas: ${res.renomeadas} renomeada(s), ${res.crates_atualizadas} crate(s) atualizada(s).`);
      await runScan();
    } catch (e) {
      onAddLog(`❌ Padronizar extensões: ${e}`);
    } finally {
      setNormalizingCase(false);
    }
  };

  const openInFinder = async (path: string) => {
    if (!isTauri) return;
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      await invoke('open_file_in_finder', { path });
    } catch (e) {
      onAddLog(`❌ Finder: ${e}`);
    }
  };

  const getTargetPathsForTool = (mp3Only = false) => {
    const base =
      selectedPaths.size > 0
        ? Array.from(selectedPaths)
        : filteredTracks.map((t) => t.caminho_absoluto);
    return mp3Only ? base.filter((p) => p.toLowerCase().endsWith('.mp3')) : base;
  };

  const cancelTask = async () => {
    if (!isTauri) return;
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const ok = await invoke<boolean>('cancel_format_studio_task');
      if (ok) {
        onAddLog('🛑 Operação interrompida pelo usuário.');
      }
    } catch (e) {
      onAddLog(`⚠️ Falha ao cancelar operação: ${e}`);
    }
  };

  const executeFake320Audit = async (targets: string[]) => {
    setBusyTool('fake320');
    setProgress({ processados: 0, total: targets.length });
    onAddLog(`🔬 Auditando Fake 320 / Upscale em ${targets.length} faixa(s)...`);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const raw = await invoke<string>('audit_fake_320_batch', { paths: targets });
      const res = JSON.parse(raw);
      if (res.sucesso) {
        const nextMap: Record<string, { fake_320: boolean; motivo: string }> = { ...fake320Map };
        (res.resultados || []).forEach((r: any) => {
          nextMap[r.caminho_absoluto] = { fake_320: Boolean(r.fake_320), motivo: r.motivo || '' };
        });
        setFake320Map(nextMap);
        onAddLog(`🔬 Auditoria Fake 320 concluída: ${res.fake_320_count} possível(is) upscale(s) em ${res.total} faixa(s).`);
      } else {
        onAddLog(`❌ Auditoria Fake 320: ${res.erro}`);
      }
    } catch (e) {
      onAddLog(`❌ Auditoria Fake 320: ${e}`);
    } finally {
      setBusyTool(null);
      setProgress(null);
    }
  };

  const runFake320Audit = () => {
    if (!isTauri || !scanData) return;
    const targets = getTargetPathsForTool(false).filter((p) => {
      const item = scanData.faixas.find((f) => f.caminho_absoluto === p);
      if (!item) return false;
      return item.bitrate_kbps >= 240 || ['.wav', '.flac', '.aif', '.aiff'].includes(item.extensao);
    });
    if (targets.length === 0) {
      onAddLog('⚠️ Nenhuma faixa >= 240 kbps ou lossless no escopo para auditar Fake 320.');
      return;
    }
    if (selectedPaths.size === 0 && targets.length > 100) {
      setConfirmState({
        open: true,
        title: `Auditar Fake 320 em ${targets.length.toLocaleString()} faixas?`,
        message: 'Nenhuma faixa foi marcada individualmente, então a auditoria espectral será executada em todas as faixas filtradas (em paralelo, com cache SQLite).',
        detail: 'Faixas já auditadas anteriormente são lidas do cache instantaneamente. Você pode parar a qualquer momento.',
        onConfirm: () => {
          setConfirmState((s) => ({ ...s, open: false }));
          executeFake320Audit(targets);
        },
      });
      return;
    }
    executeFake320Audit(targets);
  };

  const runAnalyzeVbr = async () => {
    if (!isTauri || !scanData) return;
    const targets = getTargetPathsForTool(true);
    if (targets.length === 0) {
      onAddLog('⚠️ Nenhum arquivo .mp3 no escopo para analisar VBR.');
      return;
    }
    setBusyTool('vbr_scan');
    onAddLog(`🎚️ Analisando codificação VBR/CBR em ${targets.length} arquivo(s) MP3...`);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const raw = await invoke<string>('analyze_vbr_batch', { paths: targets });
      const res = JSON.parse(raw);
      if (res.sucesso) {
        setVbrSet(new Set(res.vbr_paths || []));
        onAddLog(`🎚️ Análise VBR concluída: ${res.total_vbr} arquivo(s) VBR/ABR encontrado(s) de ${res.total_verificados} MP3.`);
      } else {
        onAddLog(`❌ Análise VBR: ${res.erro}`);
      }
    } catch (e) {
      onAddLog(`❌ Análise VBR: ${e}`);
    } finally {
      setBusyTool(null);
    }
  };

  const requestConvertVbrToCbr = () => {
    const selectedVbr = Array.from(selectedPaths).filter((p) => vbrSet.has(p));
    const targets = selectedVbr.length > 0 ? selectedVbr : Array.from(vbrSet);
    if (targets.length === 0) {
      onAddLog('⚠️ Execute "Analisar VBR" primeiro ou selecione faixas VBR.');
      return;
    }
    setConfirmState({
      open: true,
      title: `Converter ${targets.length} MP3 VBR → 320 kbps CBR?`,
      message: `Os arquivos MP3 VBR selecionados serão recodificados para 320 kbps CBR (${sampleRate} Hz, ID3v2.3).`,
      detail: 'Os originais vão para quarentena em ~/.serato_quarentena_audio/format_studio com tags e Serato Markers2 preservados.',
      onConfirm: async () => {
        setConfirmState((s) => ({ ...s, open: false }));
        setConverting(true);
        setProgress({ processados: 0, total: targets.length });
        try {
          const { invoke } = await import('@tauri-apps/api/core');
          const raw = await invoke<string>('convert_tracks_to_mp3', {
            paths: targets,
            bitrate: '320k',
            sampleRate,
            seratoPath: seratoPath || '',
            overwrite: true,
            reencodeMp3: true,
          });
          const res = JSON.parse(raw);
          if (res.sucesso) {
            onAddLog(`✅ VBR → 320 CBR concluído: ${res.convertidas} convertida(s), ${res.erros} erro(s).`);
            setVbrSet(new Set());
            await runScan();
          } else {
            onAddLog(`❌ VBR → CBR: ${res.erro}`);
          }
        } catch (e) {
          onAddLog(`❌ VBR → CBR: ${e}`);
        } finally {
          setConverting(false);
          setProgress(null);
        }
      },
    });
  };

  const executeAnalyzeGain = async (targets: string[]) => {
    setBusyTool('gain_scan');
    setProgress({ processados: 0, total: targets.length });
    onAddLog(`🔊 Analisando loudness (EBU R128 paralelo / alvo ${targetLufs} LUFS) em ${targets.length} faixa(s)...`);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const raw = await invoke<string>('analyze_gain_batch', { paths: targets, targetLufs });
      const res = JSON.parse(raw);
      if (res.sucesso) {
        const nextMap: Record<string, { lufs: number; true_peak: number; gain_db: number }> = { ...gainMap };
        (res.resultados || []).forEach((r: any) => {
          if (r.sucesso) {
            nextMap[r.caminho_absoluto] = {
              lufs: r.lufs,
              true_peak: r.true_peak,
              gain_db: r.gain_db,
            };
          }
        });
        setGainMap(nextMap);
        onAddLog(`🔊 Análise de ganho concluída: ${res.analisadas}/${res.total} faixas medidas.`);
      } else {
        onAddLog(`❌ Análise de ganho: ${res.erro}`);
      }
    } catch (e) {
      onAddLog(`❌ Análise de ganho: ${e}`);
    } finally {
      setBusyTool(null);
      setProgress(null);
    }
  };

  const runAnalyzeGain = () => {
    if (!isTauri || !scanData) return;
    const targets = getTargetPathsForTool(false);
    if (targets.length === 0) {
      onAddLog('⚠️ Nenhuma faixa no escopo para analisar ganho.');
      return;
    }
    if (selectedPaths.size === 0 && targets.length > 100) {
      setConfirmState({
        open: true,
        title: `Analisar ganho (LUFS) de ${targets.length.toLocaleString()} faixas?`,
        message: 'Nenhuma faixa foi marcada individualmente. A medição EBU R128 rodará em paralelo com cache SQLite incremental.',
        detail: 'Dica: faixas já medidas no cache serão puladas instantaneamente e você pode interromper a qualquer momento.',
        onConfirm: () => {
          setConfirmState((s) => ({ ...s, open: false }));
          executeAnalyzeGain(targets);
        },
      });
      return;
    }
    executeAnalyzeGain(targets);
  };

  const requestApplyGain = () => {
    const scopePaths = getTargetPathsForTool(false);
    const items = scopePaths
      .filter((p) => gainMap[p] !== undefined)
      .map((p) => ({
        caminho_absoluto: p,
        gain_db: gainMap[p].gain_db,
        true_peak: gainMap[p].true_peak,
      }));
    if (items.length === 0) {
      onAddLog('⚠️ Execute "Analisar Ganho (LUFS)" primeiro para medir as faixas.');
      return;
    }
    setConfirmState({
      open: true,
      title: `Aplicar ganho em ${items.length} faixa(s)?`,
      message:
        gainMode === 'tag'
          ? 'Modo Tag ReplayGain: grava TXXX:replaygain_track_gain em ID3v2.3 sem alterar o áudio.'
          : `Modo Áudio FFmpeg: ajusta o volume físico (alvo ${targetLufs} LUFS com proteção de pico -0.5 dBTP) e move os originais para quarentena.`,
      detail: 'As tags ID3v2.3 e Serato Markers2 são preservadas.',
      onConfirm: async () => {
        setConfirmState((s) => ({ ...s, open: false }));
        setBusyTool('gain_apply');
        setProgress({ processados: 0, total: items.length });
        try {
          const { invoke } = await import('@tauri-apps/api/core');
          const raw = await invoke<string>('apply_gain_batch', {
            itemsJson: JSON.stringify(items),
            gainMode,
            bitrate,
          });
          const res = JSON.parse(raw);
          if (res.sucesso) {
            onAddLog(`✅ Ganho aplicado (${gainMode}): ${res.aplicadas}/${res.total} faixa(s), ${res.erros} erro(s).`);
            if (gainMode === 'audio') await runScan();
          } else {
            onAddLog(`❌ Aplicar ganho: ${res.erro}`);
          }
        } catch (e) {
          onAddLog(`❌ Aplicar ganho: ${e}`);
        } finally {
          setBusyTool(null);
          setProgress(null);
        }
      },
    });
  };

  const requestCleanIncompatibleNames = () => {
    if (!scanData) return;
    const targets =
      selectedPaths.size > 0
        ? Array.from(selectedPaths)
        : scanData.faixas
            .filter((t) => t.anomalias.includes('nome_incompativel') || t.anomalias.includes('espacos_duplos'))
            .map((t) => t.caminho_absoluto);
    if (targets.length === 0) {
      onAddLog('✅ Nenhum arquivo com caracteres incompatíveis ou espaços duplos encontrado.');
      return;
    }
    setConfirmState({
      open: true,
      title: `Limpar nomes de ${targets.length} arquivo(s)?`,
      message: `Caracteres inválidos para CDJ/FAT32 (* ? : " < > | \\, emojis, espaços duplos) serão higienizados${stripAccents ? ' e acentos removidos' : ''}.`,
      detail: 'As referências nas .crates do Serato serão atualizadas automaticamente.',
      onConfirm: async () => {
        setConfirmState((s) => ({ ...s, open: false }));
        setBusyTool('clean_names');
        try {
          const { invoke } = await import('@tauri-apps/api/core');
          const raw = await invoke<string>('clean_incompatible_filenames', {
            paths: targets,
            seratoPath: seratoPath || '',
            stripAccents,
          });
          const res = JSON.parse(raw);
          if (res.sucesso) {
            onAddLog(`🧹 Nomes limpos: ${res.renomeadas} renomeado(s), ${res.crates_atualizadas} crate(s) atualizada(s).`);
            await runScan();
          } else {
            onAddLog(`❌ Limpeza de nomes: ${res.erro}`);
          }
        } catch (e) {
          onAddLog(`❌ Limpeza de nomes: ${e}`);
        } finally {
          setBusyTool(null);
        }
      },
    });
  };

  const rg = scanData?.resumo_geral;

  return (
    <div className="flex flex-col gap-4 pb-6">
      {/* Cabeçalho */}
      <div className="glass-panel border border-serato-cardBorder rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-amber-500/15 border border-amber-500/40 text-amber-400">
            <FileAudio className="w-5 h-5" />
          </div>
          <div>
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              Extensões, Caminhos Absolutos & Conversor MP3
              <span className="text-[10px] font-mono px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-300 border border-amber-500/30">
                Padronização Serato
              </span>
            </h3>
            <p className="text-xs text-serato-muted">
              Audite todos os formatos de áudio no disco, copie caminhos absolutos e converta faixas para MP3 320 kbps com atualização das crates.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={runScan}
            disabled={loading || converting || !mp3Path}
            className="flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-bold bg-serato-cyan text-black hover:brightness-110 disabled:opacity-50 transition cursor-pointer"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            <span>{loading ? 'Escaneando...' : 'Escanear Extensões'}</span>
          </button>
          <button
            type="button"
            onClick={exportPathsTxt}
            disabled={!filteredTracks.length}
            className="flex items-center gap-1.5 px-3 py-2 rounded-xl text-xs font-semibold bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10 disabled:opacity-40 transition cursor-pointer"
          >
            <Download className="w-3.5 h-3.5" />
            <span>Exportar Caminhos</span>
          </button>
        </div>
      </div>

      {/* KPIs Principais */}
      {rg && (
        <div className="grid grid-cols-2 lg:grid-cols-5 gap-3">
          <div className="glass-panel border border-serato-cardBorder rounded-xl p-3">
            <div className="text-[10px] font-mono uppercase text-slate-400">Total de Faixas</div>
            <div className="text-2xl font-mono font-bold text-white mt-0.5">{rg.total_arquivos.toLocaleString()}</div>
            <div className="text-[11px] text-slate-400 mt-0.5">{rg.tamanho_total_gb} GB no disco</div>
          </div>
          <div className="glass-panel border border-emerald-500/25 rounded-xl p-3">
            <div className="text-[10px] font-mono uppercase text-slate-400">Padrão MP3</div>
            <div className="text-2xl font-mono font-bold text-emerald-400 mt-0.5">{rg.total_mp3.toLocaleString()}</div>
            <div className="text-[11px] text-emerald-300/80 mt-0.5">
              {rg.total_arquivos > 0 ? Math.round((rg.total_mp3 / rg.total_arquivos) * 100) : 0}% da biblioteca
            </div>
          </div>
          <div className={`glass-panel rounded-xl p-3 border ${rg.total_nao_mp3 > 0 ? 'border-amber-500/40' : 'border-serato-cardBorder'}`}>
            <div className="text-[10px] font-mono uppercase text-slate-400">Outros Formatos</div>
            <div className={`text-2xl font-mono font-bold mt-0.5 ${rg.total_nao_mp3 > 0 ? 'text-amber-400' : 'text-slate-300'}`}>
              {rg.total_nao_mp3.toLocaleString()}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">WAV / M4A / FLAC / AIFF</div>
          </div>
          <div className="glass-panel border border-serato-cyan/25 rounded-xl p-3">
            <div className="text-[10px] font-mono uppercase text-slate-400">Alocadas em Crates</div>
            <div className="text-2xl font-mono font-bold text-serato-cyan mt-0.5">{rg.arquivos_em_crates.toLocaleString()}</div>
            <div className="text-[11px] text-slate-400 mt-0.5">Relink automático ativo</div>
          </div>
          <div className="glass-panel border border-rose-500/25 rounded-xl p-3">
            <div className="text-[10px] font-mono uppercase text-slate-400">Sem BPM</div>
            <div className={`text-2xl font-mono font-bold mt-0.5 ${rg.sem_bpm > 0 ? 'text-rose-400' : 'text-emerald-400'}`}>
              {rg.sem_bpm.toLocaleString()}
            </div>
            <div className="text-[11px] text-slate-400 mt-0.5">Clique para filtrar abaixo</div>
          </div>
        </div>
      )}

      {/* Resumo por Extensão + Quadro de Ferramentas */}
      {scanData && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-3">
          {/* Distribuição por Extensão */}
          <div className="lg:col-span-5 glass-panel border border-serato-cardBorder rounded-2xl p-4 flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-bold uppercase tracking-wider text-white flex items-center gap-2">
                <Disc className="w-4 h-4 text-serato-cyan" />
                Resumo por Extensão
              </h4>
              {extFilter !== 'all' && (
                <button
                  type="button"
                  onClick={() => setExtFilter('all')}
                  className="text-[11px] text-serato-cyan hover:underline cursor-pointer"
                >
                  Limpar filtro
                </button>
              )}
            </div>
            <div className="space-y-2 max-h-60 overflow-y-auto pr-1">
              {scanData.resumo_extensoes.map((ext) => {
                const active = extFilter === ext.extensao;
                return (
                  <button
                    key={ext.extensao}
                    type="button"
                    onClick={() => setExtFilter(active ? 'all' : ext.extensao)}
                    className={`w-full text-left p-2.5 rounded-xl border transition cursor-pointer ${
                      active
                        ? 'bg-serato-cyan/15 border-serato-cyan/50'
                        : 'bg-black/25 border-white/5 hover:border-white/20'
                    }`}
                  >
                    <div className="flex items-center justify-between text-xs mb-1">
                      <span className="font-mono font-bold text-white flex items-center gap-2">
                        {ext.extensao.toUpperCase()}
                        {ext.padrao_mp3 ? (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 font-normal">Padrão</span>
                        ) : (
                          <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 font-normal">Converter</span>
                        )}
                      </span>
                      <span className="font-mono text-slate-300">
                        {ext.quantidade.toLocaleString()} ({ext.percentual}%) · {ext.tamanho_mb >= 1024 ? `${ext.tamanho_gb} GB` : `${ext.tamanho_mb} MB`}
                      </span>
                    </div>
                    <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                      <div
                        className={`h-full ${ext.padrao_mp3 ? 'bg-emerald-400' : 'bg-amber-400'}`}
                        style={{ width: `${Math.max(2, ext.percentual)}%` }}
                      />
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Quadro de Ferramentas & Conversor */}
          <div className="lg:col-span-7 glass-panel border border-serato-cardBorder rounded-2xl p-4 flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <h4 className="text-xs font-bold uppercase tracking-wider text-white flex items-center gap-2">
                <Wrench className="w-4 h-4 text-amber-400" />
                Quadro de Ferramentas & Conversor MP3
              </h4>
              <span className={`text-[10px] font-mono px-2 py-0.5 rounded-full border ${
                scanData.ffmpeg_disponivel
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                  : 'bg-rose-500/15 text-rose-300 border-rose-500/30'
              }`}>
                {scanData.ffmpeg_disponivel ? 'FFmpeg OK' : 'FFmpeg Ausente'}
              </span>
            </div>

            {/* Controles do Conversor */}
            <div className="p-3 rounded-xl bg-black/30 border border-white/10 space-y-2.5">
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <label className="flex items-center gap-1.5 text-slate-300">
                  <span>Bitrate:</span>
                  <select
                    value={bitrate}
                    onChange={(e) => setBitrate(e.target.value as '320k' | '256k' | '192k')}
                    className="bg-serato-dark border border-serato-cardBorder rounded-lg px-2 py-1 text-white font-mono text-xs"
                  >
                    <option value="320k">320 kbps CBR (Padrão DJ)</option>
                    <option value="256k">256 kbps CBR</option>
                    <option value="192k">192 kbps CBR</option>
                  </select>
                </label>
                <label className="flex items-center gap-1.5 text-slate-300">
                  <span>Sample Rate:</span>
                  <select
                    value={sampleRate}
                    onChange={(e) => setSampleRate(Number(e.target.value) as 44100 | 48000)}
                    className="bg-serato-dark border border-serato-cardBorder rounded-lg px-2 py-1 text-white font-mono text-xs"
                  >
                    <option value={44100}>44.1 kHz (CDJ / Serato)</option>
                    <option value={48000}>48.0 kHz</option>
                  </select>
                </label>
                <label className="flex items-center gap-1.5 text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={overwriteExisting}
                    onChange={(e) => setOverwriteExisting(e.target.checked)}
                  />
                  <span>Sobrescrever .mp3 se já existir</span>
                </label>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={requestConvertSelected}
                  disabled={converting || !scanData.ffmpeg_disponivel || selectedPaths.size === 0}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold bg-amber-500 text-black hover:bg-amber-400 disabled:opacity-40 transition cursor-pointer"
                >
                  {converting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ArrowRightLeft className="w-3.5 h-3.5" />}
                  <span>Converter Selecionadas ({selectedPaths.size})</span>
                </button>
                <button
                  type="button"
                  onClick={requestConvertAllNonMp3}
                  disabled={converting || !scanData.ffmpeg_disponivel || (rg?.total_nao_mp3 || 0) === 0}
                  className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-bold bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 hover:bg-emerald-500/30 disabled:opacity-40 transition cursor-pointer"
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  <span>Padronizar Todas Não-MP3 ({rg?.total_nao_mp3 || 0})</span>
                </button>
                <button
                  type="button"
                  onClick={selectAllFilteredNonMp3}
                  disabled={(rg?.total_nao_mp3 || 0) === 0}
                  className="px-2.5 py-1.5 rounded-lg text-xs text-slate-300 bg-white/5 hover:bg-white/10 border border-white/10 disabled:opacity-40 transition cursor-pointer"
                >
                  Selecionar Não-MP3
                </button>
              </div>

              {progress && (
                <div className="space-y-1 pt-1">
                  <div className="h-1.5 w-full bg-serato-dark rounded-full overflow-hidden">
                    <div
                      className="h-full bg-amber-400 transition-all"
                      style={{ width: `${Math.round((progress.processados / Math.max(1, progress.total)) * 100)}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-[11px] font-mono text-slate-300 truncate">
                      {progress.processados}/{progress.total} — {progress.arquivo || ''}
                    </p>
                    <button
                      type="button"
                      onClick={cancelTask}
                      className="px-2 py-0.5 rounded text-[10px] font-bold bg-rose-500/20 text-rose-300 border border-rose-500/40 hover:bg-rose-500/30 shrink-0 cursor-pointer"
                    >
                      Parar
                    </button>
                  </div>
                </div>
              )}

              <p className="text-[11px] text-slate-400 flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 text-emerald-400 shrink-0" />
                Originais movidos para <code className="text-slate-300">~/.serato_quarentena_audio/format_studio</code> · ID3v2.3 + Serato Markers2 preservados · Crates atualizadas.
              </p>
            </div>

            {/* Ferramentas Rápidas de Auditoria */}
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              <button
                type="button"
                onClick={runNormalizeCase}
                disabled={normalizingCase || (rg?.extensoes_maiusculas || 0) === 0}
                className="p-2.5 rounded-xl bg-black/25 border border-white/10 hover:border-sky-400/40 text-left disabled:opacity-40 transition cursor-pointer"
              >
                <div className="text-[11px] font-bold text-sky-300">Padronizar .MP3 → .mp3</div>
                <div className="text-[10px] text-slate-400 mt-0.5">{rg?.extensoes_maiusculas || 0} arquivo(s) maiúsculo(s)</div>
              </button>
              <button
                type="button"
                onClick={() => setAnomalyFilter(anomalyFilter === 'sample_rate_atipico' ? 'all' : 'sample_rate_atipico')}
                className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                  anomalyFilter === 'sample_rate_atipico'
                    ? 'bg-orange-500/15 border-orange-400/50'
                    : 'bg-black/25 border-white/10 hover:border-orange-400/40'
                }`}
              >
                <div className="text-[11px] font-bold text-orange-300">Sample Rate Atípico</div>
                <div className="text-[10px] text-slate-400 mt-0.5">{rg?.sample_rate_atipico || 0} fora de 44.1/48 kHz</div>
              </button>
              <button
                type="button"
                onClick={() => setAnomalyFilter(anomalyFilter === 'caminho_longo' ? 'all' : 'caminho_longo')}
                className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                  anomalyFilter === 'caminho_longo'
                    ? 'bg-rose-500/15 border-rose-400/50'
                    : 'bg-black/25 border-white/10 hover:border-rose-400/40'
                }`}
              >
                <div className="text-[11px] font-bold text-rose-300">Caminhos Longos (&gt;220)</div>
                <div className="text-[10px] text-slate-400 mt-0.5">{rg?.caminhos_longos || 0} risco em USB/FAT32</div>
              </button>
              <button
                type="button"
                onClick={() => setAnomalyFilter(anomalyFilter === 'espacos_duplos' ? 'all' : 'espacos_duplos')}
                className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                  anomalyFilter === 'espacos_duplos'
                    ? 'bg-purple-500/15 border-purple-400/50'
                    : 'bg-black/25 border-white/10 hover:border-purple-400/40'
                }`}
              >
                <div className="text-[11px] font-bold text-purple-300">Espaços Duplos</div>
                <div className="text-[10px] text-slate-400 mt-0.5">{rg?.espacos_duplos || 0} nome(s) com "  "</div>
              </button>
              <button
                type="button"
                onClick={() => setAnomalyFilter(anomalyFilter === 'sem_bpm' ? 'all' : 'sem_bpm')}
                className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                  anomalyFilter === 'sem_bpm'
                    ? 'bg-red-500/15 border-red-400/50'
                    : 'bg-black/25 border-white/10 hover:border-red-400/40'
                }`}
              >
                <div className="text-[11px] font-bold text-red-300">Filtrar Sem BPM</div>
                <div className="text-[10px] text-slate-400 mt-0.5">{rg?.sem_bpm || 0} faixa(s) sem TBPM válido</div>
              </button>
              <button
                type="button"
                onClick={() => { setExtFilter('non_mp3'); setAnomalyFilter('all'); }}
                className={`p-2.5 rounded-xl border text-left transition cursor-pointer ${
                  extFilter === 'non_mp3'
                    ? 'bg-amber-500/15 border-amber-400/50'
                    : 'bg-black/25 border-white/10 hover:border-amber-400/40'
                }`}
              >
                <div className="text-[11px] font-bold text-amber-300">Apenas Não-MP3</div>
                <div className="text-[10px] text-slate-400 mt-0.5">{rg?.total_nao_mp3 || 0} faixa(s) para converter</div>
              </button>
            </div>

            {/* Ferramentas Avançadas: Fake 320, VBR, Ganho LUFS e Limpeza de Nomes */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 pt-1 border-t border-white/10">
              {/* Bloco VBR (botões separados) */}
              <div className="p-2.5 rounded-xl bg-black/30 border border-white/10 space-y-2">
                <div className="flex items-center justify-between text-[11px] font-bold text-cyan-300">
                  <span className="flex items-center gap-1.5"><Activity className="w-3.5 h-3.5" /> Auditoria & Conversão VBR</span>
                  <span className="font-mono text-[10px] text-slate-400">{vbrSet.size} VBR</span>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={runAnalyzeVbr}
                    disabled={!!busyTool || converting}
                    className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-cyan-500/15 text-cyan-300 border border-cyan-500/30 hover:bg-cyan-500/25 disabled:opacity-40 cursor-pointer"
                  >
                    {busyTool === 'vbr_scan' ? 'Analisando...' : 'Analisar VBR'}
                  </button>
                  <button
                    type="button"
                    onClick={requestConvertVbrToCbr}
                    disabled={!!busyTool || converting || vbrSet.size === 0 || !scanData.ffmpeg_disponivel}
                    className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-amber-500 text-black hover:bg-amber-400 disabled:opacity-40 cursor-pointer"
                  >
                    Converter VBR → 320 CBR
                  </button>
                </div>
              </div>

              {/* Bloco Ganho LUFS (botões separados) */}
              <div className="p-2.5 rounded-xl bg-black/30 border border-white/10 space-y-2">
                <div className="flex items-center justify-between text-[11px] font-bold text-emerald-300">
                  <span className="flex items-center gap-1.5"><Volume2 className="w-3.5 h-3.5" /> Ganho EBU R128 (LUFS)</span>
                  <span className="font-mono text-[10px] text-slate-400">{Object.keys(gainMap).length} medidas</span>
                </div>
                <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                  <select
                    value={targetLufs}
                    onChange={(e) => setTargetLufs(Number(e.target.value) as -9 | -11 | -14)}
                    className="bg-serato-dark border border-serato-cardBorder rounded px-1.5 py-0.5 text-white font-mono"
                  >
                    <option value={-9}>-9 LUFS (Club)</option>
                    <option value={-11}>-11 LUFS</option>
                    <option value={-14}>-14 LUFS</option>
                  </select>
                  <select
                    value={gainMode}
                    onChange={(e) => setGainMode(e.target.value as 'tag' | 'audio')}
                    className="bg-serato-dark border border-serato-cardBorder rounded px-1.5 py-0.5 text-white font-mono"
                  >
                    <option value="tag">Tag ReplayGain</option>
                    <option value="audio">Áudio FFmpeg</option>
                  </select>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    type="button"
                    onClick={runAnalyzeGain}
                    disabled={!!busyTool || converting || !scanData.ffmpeg_disponivel}
                    className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/25 disabled:opacity-40 cursor-pointer"
                  >
                    {busyTool === 'gain_scan' ? 'Analisando...' : 'Analisar Ganho'}
                  </button>
                  <button
                    type="button"
                    onClick={requestApplyGain}
                    disabled={!!busyTool || converting || Object.keys(gainMap).length === 0}
                    className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-emerald-500 text-black hover:bg-emerald-400 disabled:opacity-40 cursor-pointer"
                  >
                    Aplicar Ganho
                  </button>
                </div>
              </div>

              {/* Bloco Fake 320 / Upscale */}
              <div className="p-2.5 rounded-xl bg-black/30 border border-white/10 flex items-center justify-between gap-2">
                <div>
                  <div className="text-[11px] font-bold text-rose-300">Fake 320 / Upscale</div>
                  <div className="text-[10px] text-slate-400">
                    {Object.values(fake320Map).filter((v) => v.fake_320).length} suspeita(s) detectada(s)
                  </div>
                </div>
                <button
                  type="button"
                  onClick={runFake320Audit}
                  disabled={!!busyTool || converting || !scanData.ffmpeg_disponivel}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-rose-500/15 text-rose-300 border border-rose-500/30 hover:bg-rose-500/25 disabled:opacity-40 cursor-pointer shrink-0"
                >
                  {busyTool === 'fake320' ? 'Auditando...' : 'Auditar Fake 320'}
                </button>
              </div>

              {/* Bloco Limpeza de Caracteres Incompatíveis */}
              <div className="p-2.5 rounded-xl bg-black/30 border border-white/10 flex items-center justify-between gap-2">
                <div>
                  <div className="text-[11px] font-bold text-pink-300 flex items-center gap-1">
                    <Type className="w-3.5 h-3.5" /> Limpar Caracteres (CDJ)
                  </div>
                  <label className="flex items-center gap-1 text-[10px] text-slate-400 cursor-pointer mt-0.5">
                    <input type="checkbox" checked={stripAccents} onChange={(e) => setStripAccents(e.target.checked)} />
                    <span>Remover acentos ({rg?.incompativeis_nome || 0} inválidos)</span>
                  </label>
                </div>
                <button
                  type="button"
                  onClick={requestCleanIncompatibleNames}
                  disabled={!!busyTool || converting}
                  className="px-2.5 py-1.5 rounded-lg text-[11px] font-semibold bg-pink-500/15 text-pink-300 border border-pink-500/30 hover:bg-pink-500/25 disabled:opacity-40 cursor-pointer shrink-0"
                >
                  {busyTool === 'clean_names' ? 'Limpando...' : 'Limpar Nomes'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Barra de Busca e Tabela de Caminhos Absolutos */}
      <div className="glass-panel border border-serato-cardBorder rounded-2xl p-4 flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="relative flex-1 min-w-[240px]">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              placeholder="Buscar por nome, caminho absoluto ou crate..."
              className="w-full bg-black/30 border border-serato-cardBorder rounded-xl pl-8 pr-3 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-serato-cyan"
            />
          </div>
          <div className="flex items-center gap-2 text-xs">
            <Filter className="w-3.5 h-3.5 text-slate-400" />
            <select
              value={extFilter}
              onChange={(e) => setExtFilter(e.target.value)}
              className="bg-black/30 border border-serato-cardBorder rounded-lg px-2 py-1 text-xs text-white"
            >
              <option value="all">Todas extensões</option>
              <option value="non_mp3">Apenas Não-MP3</option>
              {scanData?.resumo_extensoes.map((e) => (
                <option key={e.extensao} value={e.extensao}>
                  {e.extensao.toUpperCase()} ({e.quantidade})
                </option>
              ))}
            </select>
            <select
              value={anomalyFilter}
              onChange={(e) => setAnomalyFilter(e.target.value)}
              className="bg-black/30 border border-serato-cardBorder rounded-lg px-2 py-1 text-xs text-white"
            >
              <option value="all">Todas anomalias</option>
              <option value="fake_320">Fake 320 / Upscale</option>
              <option value="vbr">MP3 VBR</option>
              {Object.entries(ANOMALY_LABELS).map(([k, v]) => (
                <option key={k} value={k}>{v.label}</option>
              ))}
            </select>
            <span className="font-mono text-[11px] text-slate-400">
              {filteredTracks.length.toLocaleString()} faixa(s)
            </span>
          </div>
        </div>

        <div className="max-h-[420px] overflow-auto border border-serato-cardBorder rounded-xl">
          <table className="w-full text-[11px]">
            <thead className="sticky top-0 bg-serato-header text-serato-muted z-10">
              <tr>
                <th className="px-2 py-2 text-center w-8">
                  <button type="button" onClick={toggleSelectAllVisible} className="cursor-pointer" title="Selecionar visíveis">
                    {visibleTracks.length > 0 && visibleTracks.every((t) => selectedPaths.has(t.caminho_absoluto)) ? (
                      <CheckSquare className="w-3.5 h-3.5 text-serato-cyan" />
                    ) : (
                      <Square className="w-3.5 h-3.5" />
                    )}
                  </button>
                </th>
                <th className="text-left px-2 py-2 font-medium">Ext</th>
                <th className="text-left px-2 py-2 font-medium">Caminho Absoluto</th>
                <th className="text-right px-2 py-2 font-medium">Áudio</th>
                <th className="text-right px-2 py-2 font-medium">BPM</th>
                <th className="text-left px-2 py-2 font-medium">Crates / Alertas</th>
                <th className="text-right px-2 py-2 font-medium">Ações</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/5">
              {visibleTracks.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-slate-400">
                    {loading ? 'Escaneando biblioteca...' : 'Nenhuma faixa encontrada com os filtros atuais.'}
                  </td>
                </tr>
              ) : (
                visibleTracks.map((t) => {
                  const sel = selectedPaths.has(t.caminho_absoluto);
                  return (
                    <tr key={t.caminho_absoluto} className={`hover:bg-white/[0.03] ${sel ? 'bg-serato-cyan/5' : ''}`}>
                      <td className="px-2 py-1.5 text-center">
                        <input
                          type="checkbox"
                          checked={sel}
                          onChange={() => toggleSelect(t.caminho_absoluto)}
                        />
                      </td>
                      <td className="px-2 py-1.5 font-mono">
                        <span
                          className={`px-1.5 py-0.5 rounded text-[10px] font-bold ${
                            t.extensao === '.mp3'
                              ? 'bg-emerald-500/15 text-emerald-300'
                              : 'bg-amber-500/20 text-amber-300'
                          }`}
                        >
                          {t.extensao_original}
                        </span>
                      </td>
                      <td className="px-2 py-1.5 max-w-[440px]">
                        <div className="font-medium text-white truncate" title={t.nome}>{t.nome}</div>
                        <div className="font-mono text-[10px] text-slate-400 truncate" title={t.caminho_absoluto}>
                          {t.caminho_absoluto}
                        </div>
                      </td>
                      <td className="px-2 py-1.5 text-right font-mono text-slate-300 whitespace-nowrap">
                        <div>{t.tamanho_mb} MB</div>
                        <div className="text-[10px] text-slate-500">
                          {t.bitrate_kbps > 0 ? `${t.bitrate_kbps}k` : '—'} · {t.sample_rate > 0 ? `${(t.sample_rate / 1000).toFixed(1)}kHz` : '—'}
                        </div>
                        {gainMap[t.caminho_absoluto] && (
                          <div className="text-[10px] text-emerald-300">
                            {gainMap[t.caminho_absoluto].lufs} LUFS ({gainMap[t.caminho_absoluto].gain_db >= 0 ? '+' : ''}{gainMap[t.caminho_absoluto].gain_db}dB)
                          </div>
                        )}
                      </td>
                      <td className="px-2 py-1.5 text-right font-mono whitespace-nowrap">
                        <span className={t.bpm ? 'text-serato-cyan' : 'text-rose-400 font-bold'}>
                          {t.bpm ?? 'Sem BPM'}
                        </span>
                        {t.camelot && <div className="text-[10px] text-amber-300">{t.camelot}</div>}
                      </td>
                      <td className="px-2 py-1.5">
                        <div className="flex flex-wrap gap-1">
                          {t.em_crates.slice(0, 2).map((c) => (
                            <span key={c} className="px-1.5 py-0.5 rounded bg-serato-cyan/10 text-serato-cyan text-[10px] border border-serato-cyan/20 truncate max-w-[120px]">
                              {c}
                            </span>
                          ))}
                          {t.em_crates.length > 2 && (
                            <span className="text-[10px] text-slate-400">+{t.em_crates.length - 2}</span>
                          )}
                          {vbrSet.has(t.caminho_absoluto) && (
                            <span className="px-1.5 py-0.5 rounded text-[10px] border bg-cyan-500/15 text-cyan-300 border-cyan-500/30">
                              VBR
                            </span>
                          )}
                          {fake320Map[t.caminho_absoluto]?.fake_320 && (
                            <span
                              className="px-1.5 py-0.5 rounded text-[10px] border bg-rose-500/20 text-rose-300 border-rose-500/40"
                              title={fake320Map[t.caminho_absoluto].motivo}
                            >
                              Fake 320
                            </span>
                          )}
                          {t.anomalias
                            .filter((a) => a !== 'nao_mp3')
                            .map((a) => {
                              const meta = ANOMALY_LABELS[a];
                              return meta ? (
                                <span key={a} className={`px-1.5 py-0.5 rounded text-[10px] border ${meta.cls}`}>
                                  {meta.label}
                                </span>
                              ) : null;
                            })}
                        </div>
                      </td>
                      <td className="px-2 py-1.5 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          {onPlayTrack && (
                            <button
                              type="button"
                              onClick={() => onPlayTrack({ caminho: t.caminho_absoluto, nome: t.nome, bpm: t.bpm ?? undefined })}
                              className="p-1 rounded hover:bg-white/10 text-emerald-400 cursor-pointer"
                              title="Tocar faixa"
                            >
                              <Play className="w-3.5 h-3.5" />
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => copyToClipboard(t.caminho_absoluto)}
                            className="p-1 rounded hover:bg-white/10 text-slate-300 cursor-pointer"
                            title="Copiar caminho absoluto"
                          >
                            {copiedPath === t.caminho_absoluto ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                          </button>
                          <button
                            type="button"
                            onClick={() => openInFinder(t.caminho_absoluto)}
                            className="p-1 rounded hover:bg-white/10 text-serato-cyan cursor-pointer"
                            title="Mostrar no Finder"
                          >
                            <FolderOpen className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {filteredTracks.length > visibleTracks.length && (
          <div className="flex items-center justify-center pt-1">
            <button
              type="button"
              onClick={() => setPageSize((s) => s + 250)}
              className="px-4 py-1.5 rounded-lg text-xs font-semibold bg-white/5 hover:bg-white/10 text-slate-200 border border-white/10 cursor-pointer"
            >
              Mostrar mais ({filteredTracks.length - visibleTracks.length} restantes)
            </button>
          </div>
        )}
      </div>

      <ConfirmModal
        isOpen={confirmState.open}
        title={confirmState.title}
        message={confirmState.message}
        detail={confirmState.detail}
        confirmText="Confirmar Conversão"
        onConfirm={confirmState.onConfirm}
        onCancel={() => setConfirmState((s) => ({ ...s, open: false }))}
      />
    </div>
  );
};

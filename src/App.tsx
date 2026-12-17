import React, { useState, useEffect, useCallback } from 'react';
import { interpretSyncFinishedEvent, SyncFinishedPayload } from './utils/syncEvents';
import { Header } from './components/Header';
import { PathSelector } from './components/PathSelector';
import { SyncControls } from './components/SyncControls';
import { TerminalLogs } from './components/TerminalLogs';
import { DuplicatesAudit } from './components/DuplicatesAudit';
import { CrateTreePreview } from './components/CrateTreePreview';
import { ArchitectureGuide } from './components/ArchitectureGuide';
import { TagDoctor } from './components/TagDoctor';
import { SoundSeal } from './components/SoundSeal';
import { ReferenceMap } from './components/ReferenceMap';
import { TrackMatcher } from './components/TrackMatcher';
import { BackupManager } from './components/BackupManager';
import { AudioHealth } from './components/AudioHealth';
import { AutoCueGenerator } from './components/AutoCueGenerator';
import { LibraryTools } from './components/LibraryTools';
import { FormatStudio } from './components/FormatStudio';
import { LexiconSuite } from './components/LexiconSuite';
import { PioneerExportModal } from './components/PioneerExportModal';
import { AnalyticsDashboard } from './components/AnalyticsDashboard';
import { OrphanScannerPanel } from './components/OrphanScannerPanel';
import { AudioPlayerBar, PlayingTrackInfo } from './components/AudioPlayerBar';
import { FloatingRecognizerModal } from './components/FloatingRecognizerModal';
import { LogEntry, SyncSummary } from './types';
import { Terminal, Copy, FolderTree, BookOpen, Sparkles, Shield, Music, History, Activity, Target, Loader2, X, Library, Sun, Moon, Zap, BarChart3, Layers, HardDrive, FolderGit2, FileAudio } from 'lucide-react';


type TabId = 'logs' | 'analytics' | 'duplicates' | 'library' | 'referenceMap' | 'matcher' | 'soundSeal' | 'tagDoctor' | 'health' | 'autoCue' | 'formatStudio' | 'backups' | 'lexiconSuite';
type SyncSubTabId = 'terminal' | 'crates' | 'm3uSmart' | 'orphans';

const TAB_META: Record<TabId, { label: string; subtitle: string; icon: React.ComponentType<{ className?: string }>; iconClass: string }> = {
  logs: { label: 'Sync & Crates', subtitle: 'Analisar, ajustar crates, M3U, inteligentes e órfãos', icon: Terminal, iconClass: 'text-emerald-400' },
  analytics: { label: 'Gráficos & Resumo', subtitle: 'Gêneros, BPM, tons e mais tocadas', icon: BarChart3, iconClass: 'text-sky-400' },
  duplicates: { label: 'Músicas Repetidas', subtitle: 'Encontrar cópias duplicadas', icon: Copy, iconClass: 'text-rose-400' },
  library: { label: 'Todas as Músicas', subtitle: 'Saúde da biblioteca, novas faixas e desfazer', icon: Library, iconClass: 'text-serato-cyan' },
  referenceMap: { label: 'Mapa de Ligações', subtitle: 'Auditar caminhos das crates e propor relinks', icon: FolderGit2, iconClass: 'text-cyan-400' },
  matcher: { label: 'Trocar Arquivo', subtitle: 'Melhorar qualidade sem perder cues', icon: Music, iconClass: 'text-purple-400' },
  soundSeal: { label: 'Encontrar Perdidas', subtitle: 'Reconectar arquivos movidos', icon: Shield, iconClass: 'text-emerald-400' },
  lexiconSuite: { label: 'Exportar & USB', subtitle: 'Rekordbox, Traktor e pendrive', icon: Zap, iconClass: 'text-amber-400' },
  tagDoctor: { label: 'Corrigir Nomes', subtitle: 'Limpar títulos, artistas e tags', icon: Sparkles, iconClass: 'text-pink-400' },
  health: { label: 'Qualidade do Som', subtitle: 'Detectar arquivos ruins ou cortados', icon: Activity, iconClass: 'text-teal-400' },
  autoCue: { label: 'Pontos Auto-Cue', subtitle: 'Criar hot cues automáticos', icon: Target, iconClass: 'text-orange-400' },
  formatStudio: { label: 'Extensões & Conversor', subtitle: 'Resumo de formatos, caminhos e conversão MP3', icon: FileAudio, iconClass: 'text-amber-400' },
  backups: { label: 'Backups Seguros', subtitle: 'Restaurar crates e arquivos', icon: History, iconClass: 'text-indigo-400' },
};

const TAB_GROUPS: { label: string; tabs: TabId[] }[] = [
  { label: 'Principal', tabs: ['analytics', 'logs', 'duplicates'] },
  { label: 'Sua Biblioteca', tabs: ['library', 'referenceMap', 'soundSeal', 'matcher', 'lexiconSuite'] },
  { label: 'Limpeza & Áudio', tabs: ['tagDoctor', 'health', 'autoCue', 'formatStudio'] },
  { label: 'Segurança', tabs: ['backups'] },
];

// Tauri API dynamic loader
const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);

export const App: React.FC = () => {
  const [mp3Path, setMp3Path] = useState<string>(() => {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('serato_sync_mp3_path') || '';
    }
    return '';
  });
  const [seratoPath, setSeratoPath] = useState<string>(() => {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('serato_sync_serato_path') || '';
    }
    return '';
  });
  const [seratoAppSupportPath, setSeratoAppSupportPath] = useState<string>(() => {
    if (typeof window !== 'undefined') {
      return localStorage.getItem('serato_sync_app_support_path') || '';
    }
    return '';
  });
  const [isRunning, setIsRunning] = useState<boolean>(false);
  const [theme, setTheme] = useState<'dark' | 'light'>(() => {
    try {
      return localStorage.getItem('serato_sync_theme') === 'light' ? 'light' : 'dark';
    } catch {
      return 'dark';
    }
  });
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try {
      localStorage.setItem('serato_sync_theme', theme);
    } catch {
      /* armazenamento indisponível: o tema vale só nesta sessão */
    }
  }, [theme]);
  const [exportCsv, setExportCsv] = useState<boolean>(true);
  const [logs, setLogs] = useState<LogEntry[]>([]);
  const [summary, setSummary] = useState<SyncSummary | null>(null);
  const [approvedPlanId, setApprovedPlanId] = useState<string | null>(null);
  const [depWarnings, setDepWarnings] = useState<string[]>([]);
  const [activeTab, setActiveTab] = useState<TabId>('analytics');
  const [syncSubTab, setSyncSubTab] = useState<SyncSubTabId>('terminal');
  const [isGuideOpen, setIsGuideOpen] = useState<boolean>(false);
  const [isPioneerModalOpen, setIsPioneerModalOpen] = useState<boolean>(false);
  const [seratoRunning, setSeratoRunning] = useState<boolean>(false);
  const [syncFeedback, setSyncFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(null);
  const [fsNotification, setFsNotification] = useState<{ count: number; extensions: string[] } | null>(null);
  const [activePlayingTrack, setActivePlayingTrack] = useState<PlayingTrackInfo | null>(null);
  const [recognizerOpen, setRecognizerOpen] = useState<boolean>(false);

  // Monitoramento FSEvents em tempo real da pasta de músicas
  useEffect(() => {
    if (!isTauri || !mp3Path || !mp3Path.trim()) return;

    let unlisten: (() => void) | undefined;

    const setupWatcher = async () => {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        const { listen } = await import('@tauri-apps/api/event');

        // Ativa o watcher no backend Rust para a pasta selecionada
        await invoke('watch_music_folder', { folderPath: mp3Path });

        unlisten = await listen<{ folder: string; count: number; extensions: string[] }>(
          'fs-changes-detected',
          (event) => {
            if (event.payload && event.payload.count > 0) {
              setApprovedPlanId(null);
              setFsNotification({
                count: event.payload.count,
                extensions: event.payload.extensions,
              });
            }
          }
        );
      } catch (e) {
        // Silencioso em caso de inicialização
      }
    };

    setupWatcher();

    return () => {
      if (unlisten) unlisten();
    };
  }, [mp3Path]);

  useEffect(() => {
    if (!isTauri) return;
    const checkSerato = async () => {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        const tele = await invoke<any>('get_system_telemetry');
        if (tele) {
          setSeratoRunning(Boolean(tele.serato_running));
        }
      } catch (e) {
        // Silencioso em caso de polling
      }
    };
    checkSerato();
    const interval = setInterval(checkSerato, 2500);
    return () => clearInterval(interval);
  }, [isTauri]);

  useEffect(() => {
    if (mp3Path && mp3Path.trim()) {
      localStorage.setItem('serato_sync_mp3_path', mp3Path.trim());
    } else {
      localStorage.removeItem('serato_sync_mp3_path');
    }
  }, [mp3Path]);

  useEffect(() => {
    if (seratoPath && seratoPath.trim()) {
      localStorage.setItem('serato_sync_serato_path', seratoPath.trim());
    } else {
      localStorage.removeItem('serato_sync_serato_path');
    }
  }, [seratoPath]);

  useEffect(() => {
    if (!isTauri) return;
    (async () => {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        if (seratoAppSupportPath && seratoAppSupportPath.trim()) {
          localStorage.setItem('serato_sync_app_support_path', seratoAppSupportPath.trim());
          await invoke<string>('set_serato_app_support_path', { path: seratoAppSupportPath.trim() });
        } else {
          localStorage.removeItem('serato_sync_app_support_path');
          const resolved = await invoke<string>('get_serato_app_support_path');
          if (resolved && resolved.trim()) {
            setSeratoAppSupportPath(resolved.trim());
          }
        }
      } catch {
        // Ignora erro silenciosamente fora do ambiente Tauri
      }
    })();
  }, [seratoAppSupportPath]);

  const addLog = useCallback((message: string) => {
    const now = new Date();
    const timestamp = now.toTimeString().split(' ')[0];
    let type: LogEntry['type'] = 'info';

    if (message.includes('ANÁLISE') || message.includes('DRY-RUN')) type = 'analysis';
    else if (message.includes('🆕')) type = 'add';
    else if (message.includes('🗑️')) type = 'remove';
    else if (message.includes('🚨')) type = 'delete';
    else if (message.includes('📂 Nova Crate')) type = 'create';
    else if (message.includes('🔒') || message.includes('Trava Anti-Falso-Positivo') || message.includes('inalteradas')) type = 'cache';
    else if (message.includes('🎯') || message.includes('sucesso')) type = 'success';
    else if (message.includes('❌') || message.includes('ERRO')) type = 'error';
    else if (message.includes('⚠️')) type = 'warning';

    setLogs(prev => [
      ...prev,
      {
        id: `${Date.now()}-${Math.random().toString(36).substring(2, 6)}`,
        timestamp,
        message,
        type
      }
    ]);
  }, []);

  // Initial path detection & validation
  const handleAutoDetect = useCallback(async (forceOverride: boolean = false) => {
    if (isTauri) {
      try {
        const { invoke } = await import('@tauri-apps/api/core');

        const currentMp3 = (localStorage.getItem('serato_sync_mp3_path') || mp3Path || '').trim();
        const currentSerato = (localStorage.getItem('serato_sync_serato_path') || seratoPath || '').trim();

        const isMp3Valid = currentMp3 ? await invoke<boolean>('validate_path', { path: currentMp3 }) : false;
        const isSeratoValid = currentSerato ? await invoke<boolean>('validate_path', { path: currentSerato }) : false;

        // Se ambos forem válidos e não for um clique forçado, preserva rigorosamente a seleção do usuário
        if (!forceOverride && isMp3Valid && isSeratoValid) {
          return;
        }

        const paths = await invoke<{ mp3: string; serato: string; same_volume?: boolean }>('get_detected_paths');

        if (paths.mp3 && paths.serato && paths.same_volume === false) {
          addLog(
            `⚠️ Auto-detecção encontrou pastas em unidades diferentes (MP3=${paths.mp3} | Serato=${paths.serato}). Combinação automática bloqueada por segurança; selecione os caminhos manualmente.`
          );
          return;
        }

        // Preenche somente caminhos ausentes ou inválidos
        if (paths.mp3 && (forceOverride || !isMp3Valid)) {
          setMp3Path(paths.mp3);
        }
        if (paths.serato && (forceOverride || !isSeratoValid)) {
          setSeratoPath(paths.serato);
        }

        addLog(`🔍 Auto-detecção de pastas: MP3=${paths.mp3 || '(não localizado)'} | Serato=${paths.serato || '(não localizado)'}`);
      } catch (err) {
        addLog(`⚠️ Falha na auto-detecção via Tauri: ${err}`);
      }
    } else {
      // Browser Mock
      if (!mp3Path) setMp3Path('~/Music/MP3');
      if (!seratoPath) setSeratoPath('~/Music/_Serato_');
      addLog('🔍 Auto-detecção simulada em ambiente Web Dev.');
    }
  }, [mp3Path, seratoPath, addLog]);

  const loadCratesLibrary = useCallback(async (targetSeratoPath?: string, targetMp3Path?: string, forceDisk = false) => {
    if (!isTauri) return;
    const sp = (targetSeratoPath ?? seratoPath ?? '').trim();
    const mp = (targetMp3Path ?? mp3Path ?? '').trim();
    if (!sp) {
      setSummary(null);
      return;
    }

    try {
      const { invoke } = await import('@tauri-apps/api/core');
      // 1. Tenta carregar o último resumo completo persistido validado para esta biblioteca (exceto quando forceDisk=true)
      if (!forceDisk) {
        const savedJson = await invoke<string | null>('load_saved_summary', {
          logsDir: null,
          seratoPath: sp,
          mp3Path: mp || null
        });
        if (savedJson) {
          const parsed = JSON.parse(savedJson);
          if (parsed && parsed.crates_arvore && Object.keys(parsed.crates_arvore).length > 0) {
            setSummary(parsed);
            addLog(`📂 ${Object.keys(parsed.crates_arvore).length} crates carregadas a partir do resumo validado desta biblioteca.`);
            return;
          }
        }
      }

      // 2. Se não houver resumo salvo para esta biblioteca, faz a varredura direta dos arquivos .crate de Subcrates
      const res = await invoke<string>('load_crates_from_disk', { seratoPath: sp });
      const parsed = JSON.parse(res);
      if (parsed && parsed.sucesso && parsed.crates_arvore) {
        setSummary({
          sucesso: true,
          status_analise: 'completo',
          erros_leitura: [],
          dry_run: true,
          serato_path: sp,
          mp3_path: mp || undefined,
          total_faixas: parsed.total_faixas || 0,
          crates_gravadas: 0,
          crates_inalteradas: parsed.total_crates || 0,
          faixas_adicionadas: 0,
          faixas_removidas: 0,
          total_duplicados: 0,
          csv_duplicados: null,
          duplicados: [],
          crates_arvore: parsed.crates_arvore,
          movimentacoes: []
        });
        addLog(`📂 ${parsed.total_crates} crates físicas carregadas diretamente do disco (${parsed.total_faixas} faixas).`);
      } else {
        setSummary(null);
      }
    } catch (e) {
      setSummary(null);
    }
  }, [isTauri, seratoPath, mp3Path, addLog]);

  useEffect(() => {
    // Inicialização: preenche somente caminhos ausentes ou inválidos sem sobrescrever caminhos válidos
    handleAutoDetect(false);

    if (isTauri) {
      import('@tauri-apps/api/core').then(({ invoke }) => {
        invoke<{ warnings?: string[] }>('check_external_dependencies')
          .then((deps) => {
            if (deps && Array.isArray(deps.warnings) && deps.warnings.length > 0) {
              setDepWarnings(deps.warnings);
              deps.warnings.forEach((w) => addLog(`⚠️ [Dependência] ${w}`));
            }
          })
          .catch(() => {});
      });
    }
  }, []);

  const handleTracksRenamed = useCallback((renames: Array<{ oldPath: string; newPath: string; newName: string }>) => {
    if (!renames.length) return;
    const map = new Map(renames.map(r => [r.oldPath, r]));
    setSummary(prev => {
      if (!prev || !prev.crates_arvore) return prev;
      const nextArvore: typeof prev.crates_arvore = {};
      Object.entries(prev.crates_arvore).forEach(([k, crate]) => {
        nextArvore[k] = {
          ...crate,
          faixas: (crate.faixas || []).map(f => {
            const hit = map.get(f.caminho_abs || '') || map.get(f.caminho_rel || '');
            if (!hit) return f;
            let newRel = f.caminho_rel;
            if (f.caminho_abs && f.caminho_rel && f.caminho_abs.endsWith(f.caminho_rel)) {
              const prefix = f.caminho_abs.slice(0, f.caminho_abs.length - f.caminho_rel.length);
              if (hit.newPath.startsWith(prefix)) {
                newRel = hit.newPath.slice(prefix.length);
              }
            }
            return {
              ...f,
              nome: hit.newName,
              caminho_abs: hit.newPath,
              caminho_rel: newRel,
            };
          }),
        };
      });
      return { ...prev, crates_arvore: nextArvore };
    });
    setActivePlayingTrack(prev => {
      if (!prev) return prev;
      const hit = map.get(prev.caminho);
      return hit ? { ...prev, caminho: hit.newPath, nome: hit.newName } : prev;
    });
  }, []);

  // Ao trocar de biblioteca (MP3 ou Serato), invalida plano anterior e carrega crates da biblioteca atual
  useEffect(() => {
    setApprovedPlanId(null);
    if (isTauri && seratoPath.trim()) {
      loadCratesLibrary(seratoPath, mp3Path);
    } else if (!seratoPath.trim()) {
      setSummary(null);
    }
  }, [seratoPath, mp3Path]);

  // Setup Tauri Event Listeners
  useEffect(() => {
    let unlistenLog: (() => void) | undefined;
    let unlistenFinish: (() => void) | undefined;
    let unlistenWarning: (() => void) | undefined;

    if (isTauri) {
      import('@tauri-apps/api/event').then(({ listen }) => {
        listen<string>('sync-log', (event) => {
          const line = event.payload;
          if (line.startsWith('__PAYLOAD_JSON_SUMMARY__')) {
            try {
              const parsed = JSON.parse(line.replace('__PAYLOAD_JSON_SUMMARY__', ''));
              setSummary(parsed);
            } catch (e) {
              // ignore
            }
          } else {
            addLog(line);
          }
        }).then(unlisten => { unlistenLog = unlisten; });

        listen<SyncFinishedPayload>('sync-finished', (event) => {
          setIsRunning(false);
          const feedback = interpretSyncFinishedEvent(event?.payload);
          if (feedback.summary) {
            const sum = feedback.summary as SyncSummary;
            setSummary(sum);
          }
          // QA-03: Só libera aprovação quando feedback.ok === true e todas as condições do plano são satisfeitas
          setApprovedPlanId(feedback.canApprove ? feedback.approvedPlanId : null);
          setSyncFeedback({ type: feedback.bannerType, message: feedback.bannerMessage });
          addLog(feedback.logMessage);
        }).then(unlisten => { unlistenFinish = unlisten; });

        listen<string>('operation-in-progress-warning', (event) => {
          alert(event.payload || '⚠️ Uma atividade crítica de sincronização está em andamento. Aguarde a finalização antes de fechar o aplicativo.');
        }).then(unlisten => { unlistenWarning = unlisten; });
      });
    }

    return () => {
      if (unlistenLog) unlistenLog();
      if (unlistenFinish) unlistenFinish();
      if (unlistenWarning) unlistenWarning();
    };
  }, [addLog]);

  // Trava de segurança contra interrupção ou fechamento acidental da atividade em andamento no navegador
  useEffect(() => {
    const handleBeforeUnload = (e: BeforeUnloadEvent) => {
      if (isRunning) {
        e.preventDefault();
        e.returnValue = 'Uma atividade de sincronização está em andamento. Fechar o aplicativo agora pode corromper sua biblioteca.';
        return e.returnValue;
      }
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [isRunning]);

  // Folder Selectors via @tauri-apps/plugin-dialog
  const handleSelectMp3 = async () => {
    if (isTauri) {
      try {
        const { open } = await import('@tauri-apps/plugin-dialog');
        const selected = await open({
          directory: true,
          multiple: false,
          defaultPath: mp3Path || '/Volumes',
          title: 'Selecionar Pasta Master MP3'
        });
        if (selected && typeof selected === 'string') {
          setMp3Path(selected);
          addLog(`📂 Pasta MP3 Master selecionada: ${selected}`);
        }
      } catch (err) {
        addLog(`❌ Erro ao abrir diálogo do Finder: ${err}`);
      }
    } else {
      const promptVal = prompt('Informe o caminho da pasta MP3 Master:', mp3Path || '~/Music/MP3');
      if (promptVal) {
        setMp3Path(promptVal);
        addLog(`📂 Pasta MP3 Master definida: ${promptVal}`);
      }
    }
  };

  const handleSelectSerato = async () => {
    if (isTauri) {
      try {
        const { open } = await import('@tauri-apps/plugin-dialog');
        const selected = await open({
          directory: true,
          multiple: false,
          defaultPath: seratoPath || '/Volumes',
          title: 'Selecionar Pasta Serato'
        });
        if (selected && typeof selected === 'string') {
          setSeratoPath(selected);
          addLog(`📂 Pasta Serato selecionada: ${selected}`);
        }
      } catch (err) {
        addLog(`❌ Erro ao abrir diálogo do Finder: ${err}`);
      }
    } else {
      const promptVal = prompt('Informe o caminho da pasta Serato:', seratoPath || '~/Music/_Serato_');
      if (promptVal) {
        setSeratoPath(promptVal);
        addLog(`📂 Pasta Serato definida: ${promptVal}`);
      }
    }
  };

  const handleSelectSeratoAppSupport = async () => {
    if (isTauri) {
      try {
        const { open } = await import('@tauri-apps/plugin-dialog');
        const selected = await open({
          directory: true,
          multiple: false,
          defaultPath: seratoAppSupportPath || '~/Library/Application Support/Serato',
          title: 'Selecionar Pasta Serato App Support (v4 / Ambiente Paralelo)'
        });
        if (selected && typeof selected === 'string') {
          setSeratoAppSupportPath(selected);
          addLog(`🗄️ Serato App Support (v4) definido: ${selected}`);
        }
      } catch (err) {
        addLog(`❌ Erro ao abrir diálogo do Finder: ${err}`);
      }
    } else {
      const promptVal = prompt('Informe o caminho de Application Support/Serato:', seratoAppSupportPath || '~/Library/Application Support/Serato');
      if (promptVal) {
        setSeratoAppSupportPath(promptVal);
        addLog(`🗄️ Serato App Support (v4) definido: ${promptVal}`);
      }
    }
  };

  const handleResetSeratoAppSupport = async () => {
    if (!isTauri) {
      setSeratoAppSupportPath('~/Library/Application Support/Serato');
      return;
    }
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const resolved = await invoke<string>('set_serato_app_support_path', { path: '' });
      setSeratoAppSupportPath(resolved || '');
      addLog(`🗄️ Serato App Support restaurado para o padrão do macOS: ${resolved}`);
    } catch (err) {
      addLog(`❌ Erro ao restaurar App Support padrão: ${err}`);
    }
  };

  // Start Sync Execution (supports dry-run / simulation)
  const handleStartSync = async (dryRun: boolean = false) => {
    if (!mp3Path || !seratoPath) {
      addLog('⚠️ Por favor, selecione ambas as pastas (Músicas e Serato) antes de iniciar.');
      setActiveTab('logs');
      return;
    }

    // Trava de segurança: impede execução acidental na raiz, Mesa/Desktop ou diretório Home
    const cleanMp3 = mp3Path.trim().replace(/\/$/, '');
    if (cleanMp3 === '/' || cleanMp3.endsWith('/Desktop') || cleanMp3.endsWith('/Mesa')) {
      addLog('❌ Operação bloqueada: A pasta MP3 não pode ser a Área de Trabalho (Mesa) nem a raiz do sistema.');
      setActiveTab('logs');
      return;
    }

    if (!dryRun && isTauri) {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        const tele = await invoke<any>('get_system_telemetry');
        if (tele && tele.serato_running) {
          alert(
            "⚠️ BLOQUEIO DE SEGURANÇA ATIVO!\n\n" +
            "O Serato DJ Pro está em execução ativa no momento.\n\n" +
            "Feche o Serato DJ Pro antes de aplicar alterações ('Ajustar').\n" +
            "Enquanto o Serato estiver aberto, seu cache na memória RAM sobrescreverá e reverterá qualquer alteração física nas crates e tags quando você o fechar.\n\n" +
            "Dica: O 'Modo Análise (Sem Alterar)' pode ser executado normalmente a qualquer momento com o Serato aberto."
          );
          return;
        }
      } catch (err) {
        // Fallback para trava nativa do Tauri backend
      }
    }

    if (!dryRun && isTauri && !approvedPlanId) {
      addLog('⚠️ Plano imutável ausente. Execute o Modo Análise (Sem Alterar) primeiro antes de Ajustar.');
      setActiveTab('logs');
      return;
    }

    setIsRunning(true);
    setSyncFeedback(null);
    setLogs([]);
    setActiveTab('logs');
    if (dryRun) {
      setApprovedPlanId(null);
      addLog(`🔍 Iniciando Modo Análise (Dry Run - Sem modificações físicas no HD)...`);
    } else {
      addLog(`⚡ Executando plano imutável aprovado (${approvedPlanId || 'simulação'})...`);
    }

    if (isTauri) {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        await invoke('start_sync', {
          mp3Path,
          seratoPath,
          exportCsv,
          dryRun,
          planId: dryRun ? null : approvedPlanId
        });
      } catch (err) {
        setIsRunning(false);
        const errText = `Falha de comunicação com o backend: ${err}`;
        setSyncFeedback({ type: 'error', message: errText });
        addLog(`❌ ${errText}`);
      }
    } else {
      // Simulation mode in Web Dev Server
      addLog(`[MODO DEV SIMULAÇÃO] Executando simulação de sincronização...`);
      setTimeout(() => {
        addLog(`📂 Lendo músicas de: ${mp3Path}`);
        addLog(`📂 Gravando crates em: ${seratoPath}/Subcrates`);
        addLog(`🔍 Realizando varredura profunda e auditoria de binários...`);
        addLog(`   🆕 3 nova(s) faixa(s) adicionada(s) na Crate [Sertanejo -> 41]`);
        addLog(`   🔒 Trava Anti-Falso-Positivo: 2 crates poupadas pelo cache.`);
        addLog(`🧹 Atualizando preferências (neworder.pref) com novidades decrescentes no topo...`);
        addLog(`🎯 Sincronização concluída com sucesso! Pode abrir o Serato DJ Pro 4.`);
        setSummary({
          sucesso: true,
          dry_run: dryRun,
          total_faixas: 1420,
          crates_gravadas: dryRun ? 0 : 1,
          crates_inalteradas: 15,
          faixas_adicionadas: 3,
          faixas_removidas: 0,
          total_duplicados: 2,
          csv_duplicados: '~/SeratoSync/logs/relatorio_duplicados_simulado.csv',
          duplicados: [
            {
              id: 'dup-1',
              nome: 'Eu Falo Tudo Que Ela Gosta De Escutar.mp3',
              copia: `${mp3Path}/Funk/01`,
              original: `${mp3Path}/MegaFunk/12`,
              caminho_copia: `${mp3Path}/Funk/01/Eu Falo Tudo Que Ela Gosta De Escutar.mp3`,
              caminho_original: `${mp3Path}/MegaFunk/12/Eu Falo Tudo Que Ela Gosta De Escutar.mp3`,
              tamanho: 4532306
            },
            {
              id: 'dup-2',
              nome: '20 Century Fox Intro X Fein.mp3',
              copia: `${mp3Path}/Eletronica/05`,
              original: `${mp3Path}/Sets/01`,
              caminho_copia: `${mp3Path}/Eletronica/05/20 Century Fox Intro X Fein.mp3`,
              caminho_original: `${mp3Path}/Sets/01/20 Century Fox Intro X Fein.mp3`,
              tamanho: 7928822
            }
          ],
          movimentacoes: ['🆕 3 nova(s) faixa(s) adicionada(s) na Crate [Sertanejo -> 41]']
        });
        setIsRunning(false);
      }, 1500);
    }
  };

  const handleExportReport = async () => {
    if (!summary) return;
    try {
      const dataStr = JSON.stringify(summary, null, 2);
      const blob = new Blob([dataStr], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `serato_diagnostico_${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      addLog('📄 Relatório de auditoria exportado com sucesso (JSON).');
    } catch (e) {
      addLog(`⚠️ Falha ao exportar relatório: ${e}`);
    }
  };

  const handleOpenLogsFolder = async () => {
    if (isTauri) {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        await invoke('open_in_finder', { path: '~/SeratoSync/logs' });
      } catch (err) {
        addLog(`⚠️ Não foi possível abrir pasta no Finder: ${err}`);
      }
    } else {
      addLog('📂 No aplicativo desktop nativo, isso abre a pasta ~/SeratoSync/logs no Finder.');
    }
  };

  const handleOpenFileInFinder = async (filePath: string) => {
    if (isTauri) {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        await invoke('open_file_in_finder', { path: filePath });
        addLog(`🔍 Arquivo revelado no Finder: ${filePath.split('/').pop()}`);
      } catch (err) {
        addLog(`⚠️ Não foi possível revelar arquivo: ${err}`);
      }
    } else {
      addLog(`🔍 Revelar arquivo no Finder: ${filePath}`);
    }
  };

  const handleMoveToTrash = async (filePath: string, itemId: string): Promise<boolean> => {
    const removeMatchingDuplicate = (prev: SyncSummary): SyncSummary => {
      const removedCount = prev.duplicados.filter(d => d.id === itemId).length;
      if (removedCount === 0) {
        return prev;
      }
      return {
        ...prev,
        duplicados: prev.duplicados.filter(d => d.id !== itemId),
        total_duplicados: Math.max(0, prev.total_duplicados - removedCount),
      };
    };

    if (isTauri) {
      try {
        const { invoke } = await import('@tauri-apps/api/core');
        await invoke('move_to_trash', { path: filePath });
        addLog(`🗑️ Arquivo movido para a Lixeira do Mac: ${filePath.split('/').pop()}`);
        if (summary) {
          setSummary(removeMatchingDuplicate(summary));
        }
        return true;
      } catch (err) {
        addLog(`⚠️ Erro ao mover para a Lixeira: ${err}`);
        return false;
      }
    } else {
      addLog(`[SIMULAÇÃO] Arquivo movido para a Lixeira: ${filePath.split('/').pop()}`);
      if (summary) {
        setSummary(removeMatchingDuplicate(summary));
      }
      return true;
    }
  };

  // Atalhos de Teclado macOS Power-User (⌘+1..9 para abas, ⌘+R para Pré-avaliação / Dry Run)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // Fecha modal de ajuda com ESC
      if (e.key === 'Escape' && isGuideOpen) {
        setIsGuideOpen(false);
        return;
      }

      // Atalhos combinados com tecla Command (Mac) ou Control
      const isCmd = e.metaKey || e.ctrlKey;
      if (!isCmd) return;

      // ⌘+R: Dispara Pré-avaliação (Dry Run) segura
      if (e.key.toLowerCase() === 'r') {
        e.preventDefault();
        if (!isRunning && mp3Path && seratoPath) {
          setActiveTab('logs');
          handleStartSync(true);
        }
        return;
      }

      // ⌘+1 a ⌘+9: Alterna abas rapidamente
      const num = parseInt(e.key, 10);
      if (!isNaN(num) && num >= 1 && num <= 9) {
        e.preventDefault();
        const tabKeys: TabId[] = [
          'analytics',
          'logs',
          'duplicates',
          'library',
          'matcher',
          'soundSeal',
          'tagDoctor',
          'health',
          'autoCue'
        ];
        if (num <= tabKeys.length) {
          setActiveTab(tabKeys[num - 1]);
        }
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isGuideOpen, isRunning, mp3Path, seratoPath, handleStartSync]);

  return (
    <div className="flex flex-col h-screen min-w-0 bg-futuristic-deck text-slate-100 overflow-hidden font-sans select-none">
      <Header
        isRunning={isRunning}
        mp3Path={mp3Path}
        seratoPath={seratoPath}
        onOpenGuide={() => setIsGuideOpen(true)}
        onAddLog={addLog}
      />

      {syncFeedback && (
        <div
          role="status"
          className={`mx-3 mt-2 px-3 py-2 rounded-lg border flex items-center justify-between text-xs font-medium shrink-0 ${
            syncFeedback.type === 'success'
              ? 'bg-emerald-950/70 border-emerald-500/40 text-emerald-200'
              : 'bg-rose-950/80 border-rose-500/50 text-rose-200'
          }`}
        >
          <span>{syncFeedback.type === 'success' ? '✅' : '❌'} {syncFeedback.message}</span>
          <button
            type="button"
            onClick={() => setSyncFeedback(null)}
            className="ml-4 text-xs opacity-75 hover:opacity-100 underline"
          >
            Fechar
          </button>
        </div>
      )}

      {/* Main Container com rolagem segura em janelas menores */}
      <main className="flex-1 min-h-0 min-w-0 flex flex-col p-2 md:p-3 space-y-2 overflow-y-auto overflow-x-auto">
        {/* Step 1: Path Selection (Compact & Fixed) */}
        <div className="shrink-0">
          <PathSelector
            mp3Path={mp3Path}
            seratoPath={seratoPath}
            seratoAppSupportPath={seratoAppSupportPath}
            onSelectMp3={handleSelectMp3}
            onSelectSerato={handleSelectSerato}
            onSelectSeratoAppSupport={handleSelectSeratoAppSupport}
            onResetSeratoAppSupport={handleResetSeratoAppSupport}
            onAutoDetect={() => handleAutoDetect(true)}
            onApplyVolume={(volMp3, volSerato) => {
              setMp3Path(volMp3);
              setSeratoPath(volSerato);
              addLog(`💽 Unidade selecionada: ${volMp3.split('/')[2] || 'Volume'}`);
            }}
            disabled={isRunning}
          />
        </div>

        {/* Step 2: Controls & Metrics (Exclusivo da aba dedicada Sync & Crates) */}
        {activeTab === 'logs' && (
          <div className="shrink-0 animate-in fade-in duration-150">
            <SyncControls
              isRunning={isRunning}
              onStartSync={handleStartSync}
              canStart={Boolean(mp3Path && seratoPath)}
              hasApprovedPlan={Boolean(approvedPlanId)}
              exportCsv={exportCsv}
              setExportCsv={setExportCsv}
              summary={summary}
              seratoRunning={seratoRunning}
              onExportReport={handleExportReport}
            />
          </div>
        )}

        {/* Aviso de Dependências Externas Ausentes (FFmpeg / FFprobe / yt-dlp) */}
        {depWarnings.length > 0 && (
          <div className="bg-amber-950/30 border border-amber-500/40 px-3 py-2 rounded-lg flex items-start justify-between text-xs shrink-0 gap-2">
            <div className="space-y-0.5 text-amber-200">
              {depWarnings.map((w, idx) => (
                <div key={idx}>⚠️ {w}</div>
              ))}
            </div>
            <button
              type="button"
              onClick={() => setDepWarnings([])}
              className="text-slate-400 hover:text-white p-1 rounded transition cursor-pointer shrink-0"
              title="Fechar aviso de dependências"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Notificação FSEvents em Tempo Real: Modificações na Pasta de Música */}
        {fsNotification && !isRunning && (
          <div className="bg-amber-950/40 border border-amber-500/60 px-3 py-2 rounded-lg flex items-center justify-between text-xs shrink-0 animate-in fade-in slide-in-from-top-1 shadow-md">
            <div className="flex items-center gap-2 text-amber-300">
              <Sparkles className="w-4 h-4 text-amber-400 shrink-0 animate-pulse" />
              <span>
                <strong>{fsNotification.count}</strong> nova(s) alteração(ões) de áudio detectada(s) ({fsNotification.extensions.join(', ') || 'MP3'}). Deseja reavaliar os Crates?
              </span>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setFsNotification(null);
                  setActiveTab('logs');
                  handleStartSync(true); // Dispara pré-avaliação (Dry Run) segura
                }}
                className="text-[11px] bg-amber-400 text-black font-bold px-3 py-1 rounded hover:bg-amber-300 transition cursor-pointer shadow-sm"
              >
                Pré-avaliar Agora (Dry Run)
              </button>
              <button
                type="button"
                onClick={() => setFsNotification(null)}
                className="text-slate-400 hover:text-white p-1 rounded transition cursor-pointer"
                title="Ignorar aviso"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}

        {/* Notificador Slim quando Sincronização estiver rodando em segundo plano e usuário estiver em outra aba */}
        {isRunning && activeTab !== 'logs' && (
          <div className="bg-serato-cyan/15 border border-serato-cyan/50 px-3 py-1.5 rounded-lg flex items-center justify-between text-xs shrink-0 animate-pulse">
            <span className="flex items-center gap-2 text-serato-cyan font-bold">
              <Loader2 className="w-3.5 h-3.5 animate-spin text-serato-cyan" />
              <span>Sincronização Serato 5 ativa em segundo plano...</span>
            </span>
            <button
              type="button"
              onClick={() => setActiveTab('logs')}
              className="text-[11px] bg-serato-cyan text-black font-bold px-2.5 py-0.5 rounded hover:bg-cyan-300 transition cursor-pointer"
            >
              Ver no Terminal
            </button>
          </div>
        )}

        <div className="flex-1 min-h-0 min-w-0 flex gap-2 md:gap-3 overflow-x-auto overflow-y-hidden">
          {/* Navegação lateral agrupada responsiva */}
          <nav className="w-44 sm:w-52 lg:w-60 shrink-0 flex flex-col gap-3 overflow-y-auto p-2 rounded-2xl glass-panel border border-serato-cardBorder/80" aria-label="Seções do aplicativo">
            {TAB_GROUPS.map(group => (
              <div key={group.label} className="space-y-1">
                <div className="px-2.5 pb-0.5 text-[10px] font-mono font-bold uppercase tracking-widest text-serato-cyan/70">{group.label}</div>
                {group.tabs.map(id => {
                  const meta = TAB_META[id];
                  const Icon = meta.icon;
                  const active = activeTab === id;
                  const badge =
                    id === 'logs' && logs.length > 0 ? logs.length :
                    id === 'duplicates' && summary && summary.total_duplicados > 0 ? summary.total_duplicados : null;
                  return (
                    <button
                      key={id}
                      type="button"
                      onClick={() => setActiveTab(id)}
                      aria-current={active ? 'page' : undefined}
                      title={meta.subtitle}
                      className={`group relative w-full flex items-center gap-2.5 px-2.5 py-2 rounded-xl text-left transition-all duration-150 cursor-pointer border ${
                        active
                          ? 'bg-gradient-to-r from-serato-cyan/15 to-serato-purple/10 text-white border-serato-cyan/40 shadow-glow-cyan'
                          : 'text-serato-muted hover:text-white hover:bg-serato-hover/70 border-transparent'
                      }`}
                    >
                      {active && (
                        <span className="absolute left-0 top-2 bottom-2 w-0.5 rounded-r bg-serato-cyan" />
                      )}
                      <div className={`p-1.5 rounded-lg border shrink-0 transition ${
                        active
                          ? 'bg-serato-cyan/15 border-serato-cyan/40 text-serato-cyan'
                          : 'bg-serato-card/70 border-serato-cardBorder/70 text-serato-muted group-hover:text-white'
                      }`}>
                        <Icon className={`w-3.5 h-3.5 ${meta.iconClass}`} />
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-semibold truncate leading-tight">{meta.label}</div>
                        <div className="text-[10px] text-serato-muted truncate leading-tight mt-0.5">{meta.subtitle}</div>
                      </div>
                      {id === 'logs' && isRunning && <Loader2 className="w-3 h-3 animate-spin text-serato-cyan shrink-0" />}
                      {badge !== null && (
                        <span className="text-[10px] bg-serato-card text-serato-cyan px-1.5 py-0.5 rounded-full border border-serato-cyan/30 font-mono shrink-0">
                          {badge}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            ))}

            <div className="mt-auto pt-2 border-t border-serato-cardBorder space-y-2">
              {isRunning && (
                <div className="text-[11px] text-serato-cyan flex items-center gap-1.5 px-1">
                  <Loader2 className="w-3 h-3 animate-spin" />
                  <span>Sincronização em andamento</span>
                </div>
              )}
              <button
                type="button"
                onClick={() => setTheme(t => (t === 'dark' ? 'light' : 'dark'))}
                className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-xs font-semibold text-serato-muted hover:text-white hover:bg-serato-hover border border-serato-cardBorder cursor-pointer transition"
              >
                {theme === 'dark' ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
                <span>{theme === 'dark' ? 'Tema claro' : 'Tema escuro'}</span>
              </button>
            </div>
          </nav>

          {/* Conteúdo persistente das abas: montadas em background com 'hidden' para não interromper atividades */}
          <div className="flex-1 min-w-0 min-h-0 overflow-x-auto overflow-y-hidden flex flex-col relative">
            {/* Barra contextual do módulo ativo */}
            <div className="mb-2 px-3.5 py-2 rounded-xl glass-panel border border-serato-cardBorder/80 flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2.5 min-w-0">
                {(() => {
                  const ActiveIcon = TAB_META[activeTab].icon;
                  return <ActiveIcon className="w-4 h-4 text-serato-cyan shrink-0" />;
                })()}
                <div className="flex items-baseline gap-2 min-w-0">
                  <h2 className="text-xs font-bold uppercase tracking-wider text-white shrink-0">
                    {TAB_META[activeTab].label}
                  </h2>
                  <span className="text-[11px] text-serato-muted truncate">
                    — {TAB_META[activeTab].subtitle}
                  </span>
                </div>
              </div>
              <span className="hidden sm:inline-flex items-center gap-1.5 text-[10px] font-mono text-serato-muted bg-serato-card/80 px-2 py-0.5 rounded-md border border-serato-cardBorder">
                <span className="w-1.5 h-1.5 rounded-full bg-serato-cyan" />
                Serato 5 Ready • ⌘1–9
              </span>
            </div>
            <div className={activeTab === 'logs' ? 'flex-1 min-h-0 flex flex-col h-full gap-2.5' : 'hidden'}>
              {/* Sub-navegação consolidada de Sync & Crates */}
              <div className="flex flex-wrap items-center gap-1.5 shrink-0 border-b border-serato-cardBorder pb-2">
                {([
                  { id: 'terminal', label: 'Análise & Terminal', icon: Terminal },
                  { id: 'crates', label: 'Minhas Crates', icon: FolderTree },
                  { id: 'm3uSmart', label: 'M3U & Crates Inteligentes', icon: Layers },
                  { id: 'orphans', label: 'Arquivos Órfãos', icon: HardDrive },
                ] as { id: SyncSubTabId; label: string; icon: React.ComponentType<{ className?: string }> }[]).map(({ id, label, icon: Icon }) => (
                  <button
                    key={id}
                    type="button"
                    onClick={() => setSyncSubTab(id)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold flex items-center gap-1.5 transition cursor-pointer border ${
                      syncSubTab === id
                        ? 'bg-serato-cyan/15 text-serato-cyan border-serato-cyan/40'
                        : 'bg-serato-dark/60 text-serato-muted border-serato-cardBorder hover:text-white'
                    }`}
                  >
                    <Icon className="w-3.5 h-3.5" />
                    <span>{label}</span>
                  </button>
                ))}
              </div>

              <div className={syncSubTab === 'terminal' ? 'flex-1 min-h-0 flex flex-col h-full' : 'hidden'}>
                <TerminalLogs
                  logs={logs}
                  onClear={() => setLogs([])}
                  isRunning={isRunning}
                />
              </div>

              <div className={syncSubTab === 'crates' ? 'flex-1 min-h-0 flex flex-col h-full' : 'hidden'}>
                <CrateTreePreview
                  summary={summary}
                  seratoPath={seratoPath}
                  onOpenFileInFinder={handleOpenFileInFinder}
                  onPlayTrack={(track) => setActivePlayingTrack(track)}
                  onAddLog={addLog}
                  onTracksRenamed={handleTracksRenamed}
                  onRefreshCrates={() => loadCratesLibrary(seratoPath, mp3Path, true)}
                />
              </div>

              <div className={syncSubTab === 'm3uSmart' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
                <LibraryTools
                  mode="crates"
                  onAddLog={addLog}
                  mp3Path={mp3Path}
                  seratoPath={seratoPath}
                  onPlayTrack={(track) => setActivePlayingTrack(track)}
                />
              </div>

              <div className={syncSubTab === 'orphans' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
                <OrphanScannerPanel
                  mp3Path={mp3Path}
                  seratoPath={seratoPath}
                  onAddLog={addLog}
                  onOpenFileInFinder={handleOpenFileInFinder}
                  onMoveToTrash={handleMoveToTrash}
                  onPlayTrack={(track) => setActivePlayingTrack(track)}
                />
              </div>
            </div>

            <div className={activeTab === 'analytics' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <AnalyticsDashboard
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                isActive={activeTab === 'analytics'}
                onAddLog={addLog}
              />
            </div>

            <div className={activeTab === 'duplicates' ? 'flex-1 min-h-0 flex flex-col h-full' : 'hidden'}>
              <DuplicatesAudit
                duplicates={summary?.duplicados || []}
                csvPath={summary?.csv_duplicados || null}
                onOpenLogsFolder={handleOpenLogsFolder}
                onOpenFileInFinder={handleOpenFileInFinder}
                onMoveToTrash={handleMoveToTrash}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
                onAddLog={addLog}
              />
            </div>

            <div className={activeTab === 'tagDoctor' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <TagDoctor
                mp3Path={mp3Path}
                onAddLog={addLog}
                onOpenFileInFinder={handleOpenFileInFinder}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
              />
            </div>

            <div className={activeTab === 'soundSeal' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <SoundSeal
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                onAddLog={addLog}
                onOpenFileInFinder={handleOpenFileInFinder}
                onMoveToTrash={handleMoveToTrash}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
              />
            </div>

            <div className={activeTab === 'referenceMap' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <ReferenceMap
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                onAddLog={addLog}
                onOpenFileInFinder={handleOpenFileInFinder}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
              />
            </div>

            <div className={activeTab === 'matcher' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <TrackMatcher
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                onAddLog={addLog}
                onOpenFileInFinder={handleOpenFileInFinder}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
              />
            </div>

            <div className={activeTab === 'health' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <AudioHealth
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                onAddLog={addLog}
                onOpenFileInFinder={handleOpenFileInFinder}
                onMoveToTrash={handleMoveToTrash}
              />
            </div>

            <div className={activeTab === 'autoCue' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <AutoCueGenerator
                mp3Path={mp3Path}
                onAddLog={addLog}
                onOpenFileInFinder={handleOpenFileInFinder}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
              />
            </div>

            <div className={activeTab === 'library' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <LibraryTools
                mode="library"
                onAddLog={addLog}
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
              />
            </div>

            <div className={activeTab === 'formatStudio' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <FormatStudio
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                isTauri={isTauri}
                onAddLog={addLog}
                onPlayTrack={(track) => setActivePlayingTrack(track)}
              />
            </div>

            <div className={activeTab === 'backups' ? 'flex-1 min-h-0 overflow-y-auto pr-1 flex flex-col' : 'hidden'}>
              <BackupManager
                onAddLog={addLog}
                onOpenLogsFolder={handleOpenLogsFolder}
              />
            </div>

            <div className={activeTab === 'lexiconSuite' ? 'flex-1 min-h-0 overflow-y-auto pr-1 pb-4' : 'hidden'}>
              <LexiconSuite
                mp3Path={mp3Path}
                seratoPath={seratoPath}
                availableCrates={Object.values(summary?.crates_arvore || {}).map(c => ({
                  nome_crate: c.nome_crate,
                  nome_exibicao: c.nome_exibicao,
                  total_faixas: c.total_faixas
                }))}
                onPlayTrack={(track) => setActivePlayingTrack({ caminho: track.url, nome: track.nome, artista: track.artista })}
                onOpenFileInFinder={handleOpenFileInFinder}
                onMoveToTrash={handleMoveToTrash}
                onAddLog={addLog}
                onOpenPioneerExport={() => setIsPioneerModalOpen(true)}
              />
            </div>
          </div>
        </div>
      </main>

      {/* Barra Persistente de Áudio e Pré-Escuta de Hot Cues para DJs */}
      <AudioPlayerBar
        track={activePlayingTrack}
        onClose={() => setActivePlayingTrack(null)}
        onAddLog={addLog}
        onOpenRecognizer={() => setRecognizerOpen(v => !v)}
      />

      {/* Janela Suspensa Persistente de Identificação de Música (Shazam-Like) */}
      <FloatingRecognizerModal
        isOpen={recognizerOpen}
        onClose={() => setRecognizerOpen(false)}
        track={activePlayingTrack}
        onAddLog={addLog}
      />

      {/* Modal / Dialog do Guia Serato 4 acessível a partir da esteira de utilidades do Header */}
      {isGuideOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4 sm:p-6 animate-in fade-in">
          <div className="bg-serato-dark border border-serato-cardBorder rounded-2xl shadow-2xl w-full max-w-5xl max-h-[90vh] flex flex-col overflow-hidden">
            <div className="bg-serato-header px-5 py-3 border-b border-serato-cardBorder flex items-center justify-between shrink-0">
              <div className="flex items-center gap-2.5">
                <BookOpen className="w-5 h-5 text-serato-gold" />
                <span className="text-sm font-bold text-white font-sans">
                  Manual de Arquitetura & Engenharia • Serato DJ Pro 4
                </span>
              </div>
              <button
                type="button"
                onClick={() => setIsGuideOpen(false)}
                className="p-1 rounded-lg hover:bg-white/10 text-slate-400 hover:text-white transition cursor-pointer"
                title="Fechar (ESC)"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="overflow-y-auto flex-1 p-5">
              <ArchitectureGuide />
            </div>
          </div>
        </div>
      )}

      {/* Modal de Exportação para CDJ Pioneer USB */}
      <PioneerExportModal
        isOpen={isPioneerModalOpen}
        onClose={() => setIsPioneerModalOpen(false)}
        availableCrates={Object.keys(summary?.crates_arvore || {})}
        onAddLog={addLog}
      />
    </div>
  );
};

import React, { useState, useEffect, useMemo, useRef } from 'react';
import { Tag, Sparkles, ShieldCheck, RefreshCw, Search, ArrowRight, Music, ChevronLeft, ChevronRight, Folder, FolderTree, Disc3, Zap, CheckCircle2, Layers, ArrowUpDown, ArrowUp, ArrowDown, CheckSquare, Square, Filter, AlertTriangle, FileSpreadsheet, Play, Undo2, Wand2, Scissors, Globe, Type, Hash, HelpCircle } from 'lucide-react';
import { ConfirmModal } from './ConfirmModal';

export interface TagDoctorItem {
  id: string;
  caminho: string;
  arquivo_atual: string;
  arquivo_sugerido: string;
  nome_dj?: string;
  nome_crate?: string;
  nome_completo?: string;
  pasta: string;
  crate_raiz: string;
  crate_completa?: string;
  artista_atual: string;
  artista_sugerido: string;
  titulo_atual: string;
  titulo_sugerido: string;
  album_atual?: string;
  album_sugerido?: string;
  genero_atual?: string;
  genero_sugerido?: string;
  bpm: string;
  key: string;
  formato: string;
  precisa_limpeza: boolean;
  duplicata_hd?: boolean;
  audio_seal?: string;
  sha_verified?: boolean;
  sha_origem?: string;
  sound_copies_count?: number;
  twin_sample_fn?: string;
}

export interface CrateSubInfo {
  nome: string;
  caminho_rel: string;
  total: number;
}

export interface CrateInfo {
  nome: string;
  total: number;
  subcrates: CrateSubInfo[];
}

import { PlayingTrackInfo } from './AudioPlayerBar';

interface SmartFixDef {
  id: string;
  shortLabel: string;
  title: string;
  icon: string;
  description: string;
  variant?: 'default' | 'cyan';
  requiresParam?: boolean;
}

interface SmartFixPreviewItem {
  antigo: { titulo: string; artista: string; remixer: string; genero: string };
  proposto: { titulo: string; artista: string; remixer: string; genero: string };
  arquivo_atual?: string;
  arquivo_proposto?: string;
}

const SMART_FIXES_LIST: SmartFixDef[] = [
  {
    id: 'fix_casing',
    shortLabel: 'Fix Casing',
    title: 'Fix Casing (Capitalização DJ)',
    icon: '🔠',
    description: 'Padroniza maiúsculas e minúsculas em Títulos e Artistas, mantendo siglas de DJ (DJ, MC, VIP, BPM) em maiúsculo e preposições (da, de, the, of) em minúsculo.'
  },
  {
    id: 'replace_with_space',
    shortLabel: 'Replace Space',
    title: 'Replace With Space',
    icon: '␣',
    description: 'Substitui underscores (_), pontos soltos entre palavras (ex: Artist.Track) e códigos "%20" por espaços limpos nos Títulos e Artistas.'
  },
  {
    id: 'fix_encoded',
    shortLabel: 'Fix Encoded',
    title: 'Fix Encoded Characters',
    icon: '🌐',
    description: 'Decodifica entidades HTML (ex: &amp;) e corrige acentuação corrompida (Mojibake, ex: Ã£ → ã, Ã© → é) nos Títulos e Artistas.'
  },
  {
    id: 'extract_artist_from_title',
    shortLabel: 'Extract Artist',
    title: 'Extract Artist from Title',
    icon: '🎤',
    description: 'Extrai o Artista do Título quando o Título está no formato "Artista - Música" e a tag de Artista está vazia ou genérica (ex: Unknown).'
  },
  {
    id: 'extract_remixer',
    shortLabel: 'Extract Remixer',
    title: 'Extract Remixer',
    icon: '🎧',
    description: 'Identifica o nome do Remixer entre parênteses/colchetes no Título (ex: (Alok Remix)) e move para a tag oficial de Remixer (TPE4).'
  },
  {
    id: 'extract_mix_from_title',
    shortLabel: 'Extract Mix',
    title: 'Extract Mix From Title',
    icon: '🎛️',
    description: 'Detecta descritores de versão soltos no Título (ex: Extended Mix, Radio Edit, Club Mix) e os padroniza entre parênteses.'
  },
  {
    id: 'add_mix_parentheses',
    shortLabel: '(Mix) Padronizar',
    title: 'Add Mix Parentheses',
    icon: '',
    description: 'Garante que versões de faixa (Extended Mix, Club Mix, Dub Mix, Original Mix) no Título fiquem padronizadas entre parênteses.'
  },
  {
    id: 'remove_garbage',
    shortLabel: 'Remove Garbage',
    title: 'Remove Garbage',
    icon: '🧹',
    description: 'Remove colchetes/parênteses vazios, traços duplicados (--), aspas sobrando e sufixos de cópia (- cópia, (1)) dos Títulos e Artistas.'
  },
  {
    id: 'remove_promo',
    shortLabel: 'Remove Promo',
    title: 'Remove Promotional Text',
    icon: '📢',
    description: 'Elimina textos promocionais de pools, vídeos e bitrate (ex: [DJ Pool], (Official Video), [KondZilla], 320kbps, [HD]) das tags.'
  },
  {
    id: 'remove_number_prefix',
    shortLabel: 'Remove Numbers',
    title: 'Remove Number Prefix (01-, 02.)',
    icon: '🔢',
    description: 'Remove numerações de faixa no início do Título (ex: "01 - ", "02. "), preservando nomes de artistas com números como "50 Cent" ou "21 Savage".'
  },
  {
    id: 'remove_urls',
    shortLabel: 'Remove URLs',
    title: 'Remove URLs',
    icon: '🔗',
    description: 'Remove endereços de sites, links e domínios da web (ex: www.site.com, [mp3clan.net], RadioFLy ws) dos Títulos e Artistas.'
  },
  {
    id: 'remove_common_text',
    shortLabel: 'Remove Common Text...',
    title: 'Remover Texto Comum',
    icon: '✂️',
    description: 'Remove uma palavra, tag ou frase específica digitada por você de todos os Títulos e Artistas onde ela aparecer.',
    requiresParam: true
  },
  {
    id: 'genre_cleanup',
    shortLabel: 'Genre Cleanup',
    title: 'Genre Cleanup (Taxonomia)',
    icon: '🏷️',
    description: 'Padroniza variações na tag de Gênero conforme a taxonomia DJ (ex: "tech-house" ou "TECH HOUSE" → "Tech House").',
    variant: 'cyan'
  },
  {
    id: 'artist_cleanup',
    shortLabel: 'Artist Cleanup',
    title: 'Artist Cleanup (Colaborações)',
    icon: '👤',
    description: 'Padroniza separadores de colaborações e parcerias na tag de Artista (ex: feat., ft., vs., pres.).',
    variant: 'cyan'
  }
];

interface TagDoctorProps {
  mp3Path: string;
  onAddLog: (message: string) => void;
  onOpenFileInFinder?: (filePath: string) => void;
  onPlayTrack?: (track: PlayingTrackInfo) => void;
}

export const TagDoctor: React.FC<TagDoctorProps> = ({ mp3Path, onAddLog, onOpenFileInFinder, onPlayTrack }) => {
  const [items, setItems] = useState<TagDoctorItem[]>([]);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isApplying, setIsApplying] = useState<boolean>(false);
  const [isEnriching, setIsEnriching] = useState<boolean>(false);
  const [searchTerm, setSearchTerm] = useState<string>('');
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [renameFilesOnDisk, setRenameFilesOnDisk] = useState<boolean>(true);
  const [namingMode, setNamingMode] = useState<'full' | 'crate' | 'dj'>('full');

  // Crate e Subcrate Selection
  const [cratesList, setCratesList] = useState<CrateInfo[]>([]);
  const [selectedCrate, setSelectedCrate] = useState<string>('');
  const [selectedSubcrate, setSelectedSubcrate] = useState<string>('');
  const [includeSubcrates, setIncludeSubcrates] = useState<boolean>(true);
  const [isLoadingCrates, setIsLoadingCrates] = useState<boolean>(false);

  // Batch Execution Progress State
  const [isBatchApplying, setIsBatchApplying] = useState<boolean>(false);
  const [batchProgress, setBatchProgress] = useState<{
    processados: number;
    total: number;
    percentual: number;
    atualizados: number;
    faixa_atual: string;
  } | null>(null);

  // Apply Selected Progress State (Barra de Status Aplicar Selecionadas)
  const [applyProgress, setApplyProgress] = useState<{
    processados: number;
    total: number;
    percentual: number;
    atualizados: number;
    faixa_atual: string;
  } | null>(null);

  // Enrich Missing Artists & Titles Progress State (Barra de Status Auto-Completar)
  const [enrichProgress, setEnrichProgress] = useState<{
    processados: number;
    total: number;
    percentual: number;
    enriquecidos: number;
    faixa_atual: string;
  } | null>(null);

  // Scan Execution Progress State (Barra de Status em Tempo Real)
  const [scanProgress, setScanProgress] = useState<{
    processados: number;
    total: number;
    percentual: number;
    crate: string;
    faixa: string;
  } | null>(null);

  const [totalFound, setTotalFound] = useState<number>(0);
  const [totalDirty, setTotalDirty] = useState<number>(0);
  const [displayLimit, setDisplayLimit] = useState<number>(0); // 0 = Sem limite / Tudo numa lista só
  const [visibleCount, setVisibleCount] = useState<number>(100); // Janela virtual de rolagem contínua (zero travamento)
  const [statusFilter, setStatusFilter] = useState<'all' | 'dirty' | 'clean'>('all');
  const [sortField, setSortField] = useState<'arquivo' | 'crate' | 'tag' | 'bpm' | 'status'>('status');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');

  const [backupStatus, setBackupStatus] = useState<string | null>(null);
  const [showSmartFixes, setShowSmartFixes] = useState<boolean>(true);
  const [undoStatus, setUndoStatus] = useState<string | null>(null);
  const [isSmartFixRunning, setIsSmartFixRunning] = useState<boolean>(false);
  const [hoveredSmartFix, setHoveredSmartFix] = useState<SmartFixDef | null>(null);
  const [selectedSmartFixes, setSelectedSmartFixes] = useState<string[]>([]);
  const [smartFixParam, setSmartFixParam] = useState<string>('');
  const [smartFixPreview, setSmartFixPreview] = useState<{
    recipeName: string;
    recipes: string[];
    label: string;
    description: string;
    param?: string;
    totalScanned: number;
    matches: Map<string, SmartFixPreviewItem>;
  } | null>(null);
  const [commonTextModalOpen, setCommonTextModalOpen] = useState<boolean>(false);
  const [commonTextInput, setCommonTextInput] = useState<string>('');

  // Modal de Confirmação em Tela
  const [modalConfig, setModalConfig] = useState<{
    isOpen: boolean;
    title: string;
    message: string;
    confirmText?: string;
    variant?: 'danger' | 'warning' | 'info';
    onConfirm: () => void;
  }>({
    isOpen: false,
    title: '',
    message: '',
    onConfirm: () => {}
  });

  // Subcrates da Crate selecionada atualmente
  const activeCrateData = cratesList.find(c => c.nome === selectedCrate);

  // Total de músicas em todas as crates combinadas
  const totalLibraryCount = cratesList.reduce((acc, c) => acc + c.total, 0);

  // Calcula nome sugerido baseado no modo selecionado
  const getSuggestedName = (item: TagDoctorItem, mode: 'full' | 'crate' | 'dj'): string => {
    if (mode === 'full' && item.nome_completo) return item.nome_completo;
    if (mode === 'crate' && item.nome_crate) return item.nome_crate;
    if (mode === 'dj' && item.nome_dj) return item.nome_dj;
    return item.arquivo_sugerido;
  };

  // Carrega lista de Crates e Subcrates
  const loadCrates = async () => {
    if (!mp3Path) return;
    setIsLoadingCrates(true);
    try {
      const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
      if (isTauri) {
        const { invoke } = await import('@tauri-apps/api/core');
        const resJson = await invoke<string>('list_crates_tag_doctor', { mp3Path });
        const data = JSON.parse(resJson);
        if (data.sucesso && data.crates) {
          setCratesList(data.crates);
        }
      }
    } catch (e) {
      console.error('Falha ao listar crates:', e);
    } finally {
      setIsLoadingCrates(false);
    }
  };

  // Carrega lista de faixas conforme filtros (tudo numa lista só ou com limite customizável)
  const loadScan = async (
    targetPage: number = 1,
    search: string = searchTerm,
    crate: string = selectedCrate,
    sub: string = selectedSubcrate,
    incSubs: boolean = includeSubcrates,
    mode: 'full' | 'crate' | 'dj' = namingMode,
    limit: number = displayLimit
  ) => {
    if (!mp3Path) {
      onAddLog('⚠️ Selecione a pasta MP3 Master antes de rodar o Higienizador de Tags.');
      return;
    }

    setIsLoading(true);
    setSmartFixPreview(null);
    const filterLabel = sub
      ? `Subcrate: ${crate} -> ${sub}`
      : crate
        ? `Crate: ${crate} ${incSubs ? '(com subcrates)' : '(apenas raiz)'}`
        : 'Biblioteca Completa';

    onAddLog(`🔍 Higienizador: Escaneando ${filterLabel}...`);

    try {
      const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
      if (isTauri) {
        const { invoke } = await import('@tauri-apps/api/core');
        const resJson = await invoke<string>('scan_tags_doctor', {
          mp3Path,
          limit: limit <= 0 ? 0 : limit,
          offset: 0,
          search: search || null,
          crateRaiz: crate || null,
          subcrate: sub || null,
          includeSubcrates: incSubs,
          namingMode: mode
        });
        const data = JSON.parse(resJson);

        if (data.sucesso) {
          setItems(data.items || []);
          setTotalFound(data.total_encontrados || 0);
          setTotalDirty(data.total_precisam_limpeza || 0);
          const dirtyOnPage = (data.items || [])
            .filter((it: TagDoctorItem) => it.precisa_limpeza)
            .map((it: TagDoctorItem) => it.id);
          setSelectedIds(new Set(dirtyOnPage));
          const cacheInfo = typeof data.cache_hits === 'number'
            ? ` (Cache SQLite: ${data.cache_hits} hits, ${data.cache_misses || 0} lidos do disco)`
            : '';
          onAddLog(`✅ Análise concluída: ${data.total_encontrados} faixas verificadas (${data.total_precisam_limpeza} precisam de ajuste)${cacheInfo}.`);
        } else {
          onAddLog(`❌ Erro no scanner de tags: ${data.erro}`);
        }
      }
    } catch (e) {
      onAddLog(`❌ Falha ao invocar scan_tags_doctor: ${e}`);
    } finally {
      setIsLoading(false);
      setScanProgress(null);
    }
  };

  const latestScanRef = useRef({
    searchTerm,
    selectedCrate,
    selectedSubcrate,
    includeSubcrates,
    namingMode,
    displayLimit,
    loadScan,
  });
  latestScanRef.current = {
    searchTerm,
    selectedCrate,
    selectedSubcrate,
    includeSubcrates,
    namingMode,
    displayLimit,
    loadScan,
  };

  // Itens filtrados e ordenados em tempo real (sem abas)
  const filteredAndSortedItems = useMemo(() => {
    let result = [...items];

    if (smartFixPreview) {
      result = result.filter(it => smartFixPreview.matches.has(it.caminho));
    } else if (statusFilter === 'dirty') {
      result = result.filter(it => it.precisa_limpeza);
    } else if (statusFilter === 'clean') {
      result = result.filter(it => !it.precisa_limpeza);
    }

    result.sort((a, b) => {
      let cmp = 0;
      if (sortField === 'arquivo') {
        cmp = a.arquivo_atual.localeCompare(b.arquivo_atual, undefined, { numeric: true, sensitivity: 'base' });
      } else if (sortField === 'crate') {
        cmp = (a.crate_completa || a.crate_raiz).localeCompare(b.crate_completa || b.crate_raiz);
      } else if (sortField === 'tag') {
        const artA = `${a.artista_sugerido || ''} - ${a.titulo_sugerido || ''}`;
        const artB = `${b.artista_sugerido || ''} - ${b.titulo_sugerido || ''}`;
        cmp = artA.localeCompare(artB, undefined, { numeric: true, sensitivity: 'base' });
      } else if (sortField === 'bpm') {
        const bpmA = parseFloat(a.bpm) || 0;
        const bpmB = parseFloat(b.bpm) || 0;
        cmp = bpmA - bpmB;
      } else if (sortField === 'status') {
        cmp = (a.precisa_limpeza === b.precisa_limpeza) ? 0 : a.precisa_limpeza ? 1 : -1;
      }
      return sortOrder === 'asc' ? cmp : -cmp;
    });

    return result;
  }, [items, statusFilter, sortField, sortOrder, smartFixPreview]);

  // Reseta a paginação virtual de rolagem contínua ao alterar filtros ou busca
  useEffect(() => {
    setVisibleCount(100);
  }, [statusFilter, sortField, sortOrder, searchTerm, selectedCrate, selectedSubcrate]);

  // Apenas a fatia visível no DOM para manter a UI a 60 FPS estáveis sem travamento
  const visibleItems = useMemo(() => {
    return filteredAndSortedItems.slice(0, visibleCount);
  }, [filteredAndSortedItems, visibleCount]);

  const handleSort = (field: 'arquivo' | 'crate' | 'tag' | 'bpm' | 'status') => {
    if (sortField === field) {
      setSortOrder(prev => prev === 'asc' ? 'desc' : 'asc');
    } else {
      setSortField(field);
      setSortOrder(field === 'status' ? 'desc' : 'asc');
    }
  };

  const handleSelectAllDisplayed = () => {
    setSelectedIds(new Set(filteredAndSortedItems.map(it => it.id)));
  };

  const handleSelectOnlyPending = () => {
    setSelectedIds(new Set(filteredAndSortedItems.filter(it => it.precisa_limpeza).map(it => it.id)));
  };

  const handleDeselectAll = () => {
    setSelectedIds(new Set());
  };

  // Escuta eventos de streaming do batch apply, apply selected, enrich e scan progress
  useEffect(() => {
    let unlistenProgress: (() => void) | undefined;
    let unlistenFinished: (() => void) | undefined;
    let unlistenScanProgress: (() => void) | undefined;
    let unlistenApplyProgress: (() => void) | undefined;
    let unlistenApplyFinished: (() => void) | undefined;
    let unlistenEnrichProgress: (() => void) | undefined;
    let unlistenEnrichFinished: (() => void) | undefined;

    const setupListeners = async () => {
      const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
      if (isTauri) {
        const { listen } = await import('@tauri-apps/api/event');

        unlistenScanProgress = await listen<any>('tag-doctor-scan-progress', (event) => {
          const payload = event.payload;
          setScanProgress({
            processados: payload.processados || 0,
            total: payload.total || 0,
            percentual: payload.percentual || 0,
            crate: payload.crate || '',
            faixa: payload.faixa || '',
          });
        });

        // Batch Apply Events
        unlistenProgress = await listen<any>('tag-doctor-batch-progress', (event) => {
          const payload = event.payload;
          setBatchProgress({
            processados: payload.processados || 0,
            total: payload.total || 0,
            percentual: payload.percentual || 0,
            atualizados: payload.atualizados || 0,
            faixa_atual: payload.faixa_atual || '',
          });
        });

        unlistenFinished = await listen<any>('tag-doctor-batch-finished', (event) => {
          const payload = event.payload;
          setIsBatchApplying(false);
          setBatchProgress(null);
          const errList = Array.isArray(payload.erros) ? payload.erros : [];
          const warnList = Array.isArray(payload.avisos) ? payload.avisos : [];
          if (payload.sucesso) {
            onAddLog(`🎉 Higienização em lote finalizada! ${payload.atualizados} de ${payload.total} faixas atualizadas com sucesso.`);
            if (warnList.length > 0) {
              onAddLog(`⚠️ Avisos: ${warnList.join(' | ')}`);
            }
            const s = latestScanRef.current;
            s.loadScan(1, s.searchTerm, s.selectedCrate, s.selectedSubcrate, s.includeSubcrates, s.namingMode, s.displayLimit);
            loadCrates();
          } else if (payload.sucesso_parcial) {
            onAddLog(`⚠️ Higienização em lote parcial: ${payload.atualizados} de ${payload.total} faixas atualizadas. Erros: ${errList.join(' | ') || payload.erro || 'Desconhecido'}`);
            const s = latestScanRef.current;
            s.loadScan(1, s.searchTerm, s.selectedCrate, s.selectedSubcrate, s.includeSubcrates, s.namingMode, s.displayLimit);
            loadCrates();
          } else {
            const errMsg = payload.erro || (errList.length > 0 ? errList.join(' | ') : 'Desconhecido');
            onAddLog(`❌ Erro no processamento em lote: ${errMsg}`);
          }
        });

        // Apply Selected Progress Events
        unlistenApplyProgress = await listen<any>('tag-doctor-apply-progress', (event) => {
          const payload = event.payload;
          setApplyProgress({
            processados: payload.processados || 0,
            total: payload.total || 0,
            percentual: payload.percentual || 0,
            atualizados: payload.atualizados || 0,
            faixa_atual: payload.faixa_atual || '',
          });
        });

        unlistenApplyFinished = await listen<any>('tag-doctor-apply-finished', (event) => {
          const payload = event.payload;
          setIsApplying(false);
          setApplyProgress(null);
          const errList = Array.isArray(payload.erros) ? payload.erros : [];
          if (payload.sucesso) {
            onAddLog(`🎉 Tags gravadas com sucesso em ${payload.atualizados} de ${payload.total || payload.total_solicitados || 0} faixa(s)!`);
            const s = latestScanRef.current;
            s.loadScan(1, s.searchTerm, s.selectedCrate, s.selectedSubcrate, s.includeSubcrates, s.namingMode, s.displayLimit);
            loadCrates();
          } else if (payload.sucesso_parcial) {
            onAddLog(`⚠️ Gravação parcial: ${payload.atualizados} de ${payload.total || payload.total_solicitados || 0} faixa(s). Erros: ${errList.join(' | ') || payload.erro || 'Desconhecido'}`);
            const s = latestScanRef.current;
            s.loadScan(1, s.searchTerm, s.selectedCrate, s.selectedSubcrate, s.includeSubcrates, s.namingMode, s.displayLimit);
            loadCrates();
          } else {
            const errMsg = payload.erro || (errList.length > 0 ? errList.join(' | ') : 'Desconhecido');
            onAddLog(`❌ Erro ao gravar tags: ${errMsg}`);
          }
        });

        // Enrich Artists Progress Events
        unlistenEnrichProgress = await listen<any>('tag-doctor-enrich-progress', (event) => {
          const payload = event.payload;
          setEnrichProgress({
            processados: payload.processados || 0,
            total: payload.total || 0,
            percentual: payload.percentual || 0,
            enriquecidos: payload.enriquecidos || 0,
            faixa_atual: payload.faixa_atual || '',
          });
        });

        unlistenEnrichFinished = await listen<any>('tag-doctor-enrich-finished', (event) => {
          const payload = event.payload;
          setIsEnriching(false);
          setEnrichProgress(null);
          if (payload.sucesso) {
            if (payload.items && payload.items.length > 0) {
              const updatedMap = new Map<string, TagDoctorItem>(payload.items.map((it: TagDoctorItem) => [it.id, it]));
              setItems(prev => prev.map(it => updatedMap.get(it.id) || it));
            }
            onAddLog(`✅ ${payload.enriquecidos || payload.total_enriquecidos || 0} faixa(s) identificadas com Artista & Título via MusicBrainz / Catálogo!`);
          } else {
            onAddLog(`❌ Erro ao auto-completar: ${payload.erro || 'Desconhecido'}`);
          }
        });
      }
    };

    setupListeners();
    loadCrates();

    return () => {
      if (unlistenScanProgress) unlistenScanProgress();
      if (unlistenProgress) unlistenProgress();
      if (unlistenFinished) unlistenFinished();
      if (unlistenApplyProgress) unlistenApplyProgress();
      if (unlistenApplyFinished) unlistenApplyFinished();
      if (unlistenEnrichProgress) unlistenEnrichProgress();
      if (unlistenEnrichFinished) unlistenEnrichFinished();
    };
  }, [mp3Path]);

  // Identificação inteligente de Artistas e Títulos Faltantes via MusicBrainz e Catálogo Local
  const handleEnrichArtists = async () => {
    const targetItems = selectedIds.size > 0
      ? items.filter(it => selectedIds.has(it.id))
      : items;

    if (targetItems.length === 0) {
      setModalConfig({
        isOpen: true,
        title: 'Nenhuma Música Carregada',
        message: 'Por favor, carregue músicas na tabela antes de executar o auto-completar.',
        confirmText: 'OK',
        variant: 'info',
        onConfirm: () => setModalConfig(prev => ({ ...prev, isOpen: false }))
      });
      return;
    }

    setEnrichProgress({
      processados: 0,
      total: targetItems.length,
      percentual: 0,
      enriquecidos: 0,
      faixa_atual: 'Iniciando identificação...'
    });
    setIsEnriching(true);
    onAddLog(`🔍 Consultando metadados e MusicBrainz para ${targetItems.length} faixa(s)...`);

    try {
      const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
      if (isTauri) {
        const { invoke } = await import('@tauri-apps/api/core');
        await invoke('enrich_missing_artists', {
          itemsJson: JSON.stringify(targetItems)
        });
      }
    } catch (e) {
      setIsEnriching(false);
      setEnrichProgress(null);
      onAddLog(`❌ Erro ao auto-completar artistas e títulos: ${e}`);
    }
  };

  // Backup seguro do master.sqlite
  const handleBackupDb = async () => {
    try {
      onAddLog('🛡️ Iniciando backup de segurança do banco do Serato (master.sqlite)...');
      const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
      if (isTauri) {
        const { invoke } = await import('@tauri-apps/api/core');
        const resJson = await invoke<string>('backup_serato_db');
        const data = JSON.parse(resJson);
        if (data.sucesso) {
          setBackupStatus(`Backup OK (${data.tamanho_mb} MB)`);
          onAddLog(`✅ ${data.mensagem}: ${data.arquivo}`);
        } else {
          onAddLog(`❌ Erro no backup: ${data.erro}`);
        }
      }
    } catch (e) {
      onAddLog(`❌ Falha ao invocar backup_serato_db: ${e}`);
    }
  };

  // Exportar faixas em planilha CSV compatível com Excel e Numbers (UTF-8 com BOM e separador ;)
  const handleExportCsv = () => {
    if (items.length === 0) {
      onAddLog('⚠️ Nenhuma faixa carregada no momento para exportar.');
      return;
    }

    // Prioridade de exportação: faixas selecionadas > faixas que precisam de ajuste > todas as faixas do escopo
    let targetItems: TagDoctorItem[] = [];
    let exportContext = '';

    if (selectedIds.size > 0) {
      targetItems = items.filter(it => selectedIds.has(it.id));
      exportContext = `${targetItems.length} faixa(s) selecionada(s)`;
    } else {
      const dirtyItems = items.filter(it => it.precisa_limpeza);
      if (dirtyItems.length > 0) {
        targetItems = dirtyItems;
        exportContext = `${dirtyItems.length} faixa(s) pendente(s) de ajuste`;
      } else {
        targetItems = items;
        exportContext = `todas as ${items.length} faixa(s) do escopo atual`;
      }
    }

    const headers = [
      'Status',
      'Como Está no Disco (Original)',
      'Nome Sugerido Padronizado',
      'Artista Atual (ID3)',
      'Artista Sugerido',
      'Título Atual (ID3)',
      'Título Sugerido',
      'Álbum Atual (ID3)',
      'Álbum Sugerido',
      'Crate Raiz',
      'Crate Completa',
      'BPM',
      'Tom Musical',
      'Formato',
      'Caminho Completo no Disco'
    ];

    const escapeCsv = (val: string | number | undefined | null) => {
      if (val === undefined || val === null) return '""';
      const str = String(val).replace(/"/g, '""');
      return `"${str}"`;
    };

    const rows = targetItems.map(it => [
      escapeCsv(it.precisa_limpeza ? 'Precisa de Ajuste' : 'Higienizada'),
      escapeCsv(it.arquivo_atual),
      escapeCsv(getSuggestedName(it, namingMode)),
      escapeCsv(it.artista_atual || ''),
      escapeCsv(it.artista_sugerido || ''),
      escapeCsv(it.titulo_atual || ''),
      escapeCsv(it.titulo_sugerido || ''),
      escapeCsv(it.album_atual || ''),
      escapeCsv(it.album_sugerido || ''),
      escapeCsv(it.crate_raiz || ''),
      escapeCsv(it.crate_completa || ''),
      escapeCsv(it.bpm || ''),
      escapeCsv(it.key || ''),
      escapeCsv(it.formato || ''),
      escapeCsv(it.caminho || '')
    ].join(';'));

    // UTF-8 BOM (\uFEFF) para compatibilidade perfeita com Excel no Windows e Mac
    const csvContent = '\uFEFF' + [headers.map(escapeCsv).join(';'), ...rows].join('\r\n');
    const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');

    const now = new Date();
    const pad = (n: number) => String(n).padStart(2, '0');
    const timestamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
    const cratePrefix = selectedCrate ? selectedCrate.replace(/[\s/\\:]+/g, '_') : 'biblioteca';
    const filename = `relatorio_tag_doctor_${cratePrefix}_${timestamp}.csv`;

    link.setAttribute('href', url);
    link.setAttribute('download', filename);
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);

    onAddLog(`📊 Planilha CSV exportada com sucesso: ${exportContext} salvas em "${filename}".`);
  };

  const STANDARD_SMART_FIX_PRESET = [
    'fix_encoded',
    'remove_urls',
    'remove_promo',
    'remove_garbage',
    'replace_with_space',
    'fix_casing',
  ];

  const handleToggleSmartFix = (fix: SmartFixDef) => {
    if (fix.requiresParam) {
      if (selectedSmartFixes.includes(fix.id)) {
        setSelectedSmartFixes(prev => prev.filter(id => id !== fix.id));
        setSmartFixParam('');
      } else {
        setCommonTextModalOpen(true);
      }
      return;
    }
    setSelectedSmartFixes(prev =>
      prev.includes(fix.id) ? prev.filter(id => id !== fix.id) : [...prev, fix.id]
    );
  };

  // Passo 1 do Smart Fix (Multi-filtro em passada única sobre índice SQLite)
  const handlePreviewSmartFixes = async (recipesToRun: string[], param?: string) => {
    if (recipesToRun.length === 0) {
      alert('Selecione ao menos um filtro Smart Fix acima antes de analisar.');
      return;
    }

    const allFiles = items.map(it => it.caminho);

    if (allFiles.length === 0) {
      if (!mp3Path) {
        alert('Selecione a pasta MP3 Master no topo antes de usar os Smart Fixes.');
        return;
      }
      setModalConfig({
        isOpen: true,
        title: 'Nenhuma Música Carregada na Tabela',
        message: 'A lista de faixas está vazia. Deseja realizar uma varredura agora para carregar as faixas da biblioteca?',
        confirmText: 'Escanear Agora',
        variant: 'info',
        onConfirm: async () => {
          setModalConfig(prev => ({ ...prev, isOpen: false }));
          await loadScan(1, searchTerm, selectedCrate, selectedSubcrate, includeSubcrates);
        }
      });
      return;
    }

    const selectedDefs = recipesToRun
      .map(id => SMART_FIXES_LIST.find(f => f.id === id))
      .filter((f): f is SmartFixDef => Boolean(f));
    const label = selectedDefs.length === 1
      ? (param ? `${selectedDefs[0].title} ("${param}")` : selectedDefs[0].title)
      : `${selectedDefs.length} filtros combinados (${selectedDefs.map(d => d.shortLabel).join(' + ')})`;
    const description = selectedDefs.length === 1
      ? selectedDefs[0].description
      : 'Execução combinada em passada única sobre o índice local.';

    setIsSmartFixRunning(true);
    onAddLog(`🔍 Smart Fix '${label}': analisando ${allFiles.length.toLocaleString()} faixa(s) via índice SQLite...`);

    const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
    if (!isTauri) {
      onAddLog(`[Simulação Web] Smart Fix '${label}' escaneado em ${allFiles.length} faixas.`);
      setIsSmartFixRunning(false);
      return;
    }

    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const resJson = await invoke<string>('apply_recipe', {
        recipeName: recipesToRun[0],
        recipes: recipesToRun,
        files: allFiles,
        param: param || null,
        dryRun: true,
        mp3Path: mp3Path || null,
        namingMode,
        renameFiles: renameFilesOnDisk
      });
      const data = JSON.parse(resJson);
      if (data.sucesso) {
        const previewItens = Array.isArray(data.itens) ? data.itens : [];
        const cacheInfo = typeof data.cache_hits === 'number'
          ? ` [Cache: ${data.cache_hits} hits / ${data.cache_misses || 0} disco]`
          : '';
        if (previewItens.length === 0) {
          setSmartFixPreview(null);
          onAddLog(`ℹ️ Smart Fix '${label}': nenhuma faixa precisou deste ajuste entre ${allFiles.length.toLocaleString()} analisadas.${cacheInfo}`);
        } else {
          const matches = new Map<string, SmartFixPreviewItem>();
          for (const it of previewItens) {
            if (it.arquivo) {
              matches.set(it.arquivo, {
                antigo: it.antigo || { titulo: '', artista: '', remixer: '', genero: '' },
                proposto: it.proposto || { titulo: '', artista: '', remixer: '', genero: '' },
                arquivo_atual: it.arquivo_atual,
                arquivo_proposto: it.arquivo_proposto
              });
            }
          }
          const matchedIds = items.filter(it => matches.has(it.caminho)).map(it => it.id);
          setSmartFixPreview({
            recipeName: recipesToRun.join('+'),
            recipes: Array.isArray(data.recipes) ? data.recipes : recipesToRun,
            label,
            description,
            param,
            totalScanned: allFiles.length,
            matches
          });
          setSelectedIds(new Set(matchedIds));
          setVisibleCount(Math.max(100, matchedIds.length));
          onAddLog(`🎯 Smart Fix '${label}': ${matches.size} faixa(s) identificada(s) em passada única${cacheInfo}.`);
        }
      } else {
        const errDetail = data.erro || data.erros?.join(', ') || data.errors?.join(', ') || 'Erro desconhecido';
        onAddLog(`❌ Falha ao identificar faixas para Smart Fix: ${errDetail}`);
        alert(`Falha no Smart Fix: ${errDetail}`);
      }
    } catch (e: any) {
      onAddLog(`❌ Erro ao executar Smart Fix: ${e}`);
      alert(`Erro ao executar Smart Fix: ${e}`);
    } finally {
      setIsSmartFixRunning(false);
    }
  };

  // Executa de fato o Smart Fix apenas nas faixas selecionadas pelo usuário na tabela (escrita única)
  const handleExecuteSmartFixPreview = () => {
    if (!smartFixPreview) return;
    const targetFiles = items
      .filter(it => smartFixPreview.matches.has(it.caminho) && selectedIds.has(it.id))
      .map(it => it.caminho);

    if (targetFiles.length === 0) {
      alert('Selecione ao menos uma faixa na tabela abaixo para aplicar a correção.');
      return;
    }

    const { recipeName, recipes, label, param, matches } = smartFixPreview;
    setModalConfig({
      isOpen: true,
      title: `Aplicar Smart Fix: ${label}`,
      message: `Deseja aplicar '${label}' nas ${targetFiles.length} faixa(s) selecionada(s)?\n\nCada arquivo será gravado apenas 1 vez com o resultado combinado, preservando 100% dos seus Hot Cues e com suporte a Undo.`,
      confirmText: 'APLICAR CORREÇÃO',
      variant: 'info',
      onConfirm: async () => {
        setModalConfig(prev => ({ ...prev, isOpen: false }));
        setIsSmartFixRunning(true);
        onAddLog(`⚡ Aplicando Smart Fix '${label}' em ${targetFiles.length} faixa(s) (escrita única)...`);

        try {
          const { invoke } = await import('@tauri-apps/api/core');
          const resJson = await invoke<string>('apply_recipe', {
            recipeName,
            recipes,
            files: targetFiles,
            param: param || null,
            dryRun: false,
            mp3Path: mp3Path || null,
            namingMode,
            renameFiles: renameFilesOnDisk
          });
          const data = JSON.parse(resJson);
          if (data.sucesso) {
            onAddLog(`✅ Smart Fix '${label}' aplicado com sucesso! (${data.affected_count || 0} alterados).`);
            setUndoStatus(`↩️ Desfazer '${label}'`);
            const appliedSet = new Set(targetFiles);
            setItems(prev =>
              prev.map(it => {
                if (!appliedSet.has(it.caminho)) return it;
                const m = matches.get(it.caminho);
                if (!m) return it;
                const newFilename = renameFilesOnDisk && m.arquivo_proposto ? m.arquivo_proposto : it.arquivo_atual;
                const newCaminho = renameFilesOnDisk && m.arquivo_proposto && it.pasta
                  ? `${it.pasta}/${m.arquivo_proposto}`
                  : it.caminho;
                return {
                  ...it,
                  caminho: newCaminho,
                  arquivo_atual: newFilename,
                  titulo_atual: m.proposto.titulo || it.titulo_atual,
                  artista_atual: m.proposto.artista || it.artista_atual,
                  genero_atual: m.proposto.genero || it.genero_atual,
                };
              })
            );
            setSmartFixPreview(null);
          } else {
            const errDetail = data.erro || data.erros?.join(', ') || data.errors?.join(', ') || 'Erro desconhecido';
            onAddLog(`❌ Falha no Smart Fix: ${errDetail}`);
            alert(`Falha no Smart Fix: ${errDetail}`);
          }
        } catch (e: any) {
          onAddLog(`❌ Erro ao executar Smart Fix: ${e}`);
          alert(`Erro ao executar Smart Fix: ${e}`);
        } finally {
          setIsSmartFixRunning(false);
        }
      }
    });
  };

  const handleCancelSmartFixPreview = () => {
    setSmartFixPreview(null);
  };

  const handleConfirmRemoveCommonText = () => {
    const textToRemove = commonTextInput.trim();
    if (!textToRemove) {
      alert('Digite o texto ou palavra que deseja remover.');
      return;
    }
    setCommonTextModalOpen(false);
    setSmartFixParam(textToRemove);
    setSelectedSmartFixes(prev =>
      prev.includes('remove_common_text') ? prev : [...prev, 'remove_common_text']
    );
  };

  const handleUndoSmartFix = async () => {
    const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
    if (!isTauri) return;
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const resJson = await invoke<string>('undo_recipe');
      const data = JSON.parse(resJson);
      if (data.sucesso) {
        onAddLog(`↩️ Undo executado com sucesso: '${data.recipe_name}' (${data.restored_count} faixas restauradas).`);
        setUndoStatus(null);
        loadScan(1, searchTerm, selectedCrate, selectedSubcrate, includeSubcrates);
      } else {
        alert(data.erro || 'Nenhuma ação recente para desfazer.');
      }
    } catch (e: any) {
      alert(`Erro ao desfazer: ${e}`);
    }
  };

  // Aplicação de tags para as faixas selecionadas da página
  const handleApplyCleanPage = () => {
    const selectedItems = items
      .filter(it => selectedIds.has(it.id))
      .map(it => ({
        ...it,
        arquivo_sugerido: getSuggestedName(it, namingMode)
      }));

    if (selectedItems.length === 0) {
      setModalConfig({
        isOpen: true,
        title: 'Nenhuma Música Selecionada',
        message: 'Por favor, selecione ao menos uma música na tabela para aplicar as correções.',
        confirmText: 'OK',
        variant: 'info',
        onConfirm: () => setModalConfig(prev => ({ ...prev, isOpen: false }))
      });
      return;
    }

    const msg = renameFilesOnDisk
      ? `Deseja regravar as tags ID3 e RENOMEAR os ${selectedItems.length} arquivos selecionados no disco?`
      : `Deseja regravar as tags ID3 oficiais dos ${selectedItems.length} arquivos selecionados?\n\n(Os nomes físicos no HD não serão alterados)`;

    setModalConfig({
      isOpen: true,
      title: 'Aplicar Correções Selecionadas',
      message: msg,
      confirmText: 'AJUSTAR',
      variant: 'info',
      onConfirm: async () => {
        setModalConfig(prev => ({ ...prev, isOpen: false }));
        setApplyProgress({
          processados: 0,
          total: selectedItems.length,
          percentual: 0,
          atualizados: 0,
          faixa_atual: 'Iniciando gravação...'
        });
        setIsApplying(true);
        onAddLog(`✍️ Gravando tags higienizadas em ${selectedItems.length} arquivo(s)...`);

        try {
          const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
          if (isTauri) {
            const { invoke } = await import('@tauri-apps/api/core');
            await invoke('apply_tags_doctor', {
              itemsJson: JSON.stringify(selectedItems),
              renameFiles: renameFilesOnDisk
            });
          }
        } catch (e) {
          setIsApplying(false);
          setApplyProgress(null);
          onAddLog(`❌ Falha ao gravar tags: ${e}`);
        }
      }
    });
  };

  // Aplicação em Lote (Crate inteira com subcrates, ou Subcrate específica, ou Toda a Biblioteca)
  const handleBatchApplyCrate = () => {
    const targetLabel = selectedSubcrate
      ? `Subcrate "${selectedCrate} -> ${selectedSubcrate}"`
      : selectedCrate
        ? `Crate "${selectedCrate}" ${includeSubcrates ? '(e todas as suas subcrates)' : '(apenas arquivos da raiz)'}`
        : 'TODA A BIBLIOTECA (todas as crates e subcrates)';

    const targetDirtyCount = items.length > 0 ? items.filter(it => it.precisa_limpeza).length : totalDirty;
    const countLabel = `${totalFound.toLocaleString()} faixas encontradas (${targetDirtyCount.toLocaleString()} precisam de ajuste)`;

    const msg = renameFilesOnDisk
      ? `⚡ Deseja aplicar a higienização de tags ID3 e RENOMEAR FISICAMENTE no disco em:\n\n📂 ${targetLabel}\n🎯 Faixas a processar: ${targetDirtyCount.toLocaleString()} faixas que precisam de ajuste\n\n(Propagandas de sites e URLs serão eliminadas e os Beatgrids/Cues continuarão 100% íntegros)`
      : `⚡ Deseja regravar as tags ID3 oficiais (preservando Serato Markers) em:\n\n📂 ${targetLabel}\n🎯 Faixas a processar: ${targetDirtyCount.toLocaleString()} faixas que precisam de ajuste\n\n(Atenção: Os nomes físicos dos arquivos no HD não serão alterados)`;

    setModalConfig({
      isOpen: true,
      title: renameFilesOnDisk ? '⚡ Higienização Completa (Tags + Renomear no HD)' : '⚡ Higienizar Tags ID3 em Lote',
      message: msg,
      confirmText: 'AJUSTAR',
      variant: 'warning',
      onConfirm: async () => {
        setModalConfig(prev => ({ ...prev, isOpen: false }));
        setIsBatchApplying(true);
        setBatchProgress({
          processados: 0,
          total: targetDirtyCount,
          percentual: 0,
          atualizados: 0,
          faixa_atual: 'Iniciando varredura e gravação em lote...'
        });

        onAddLog(`⚡ Disparando processamento em lote para ${targetLabel}...`);

        try {
          const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
          if (isTauri) {
            const { invoke } = await import('@tauri-apps/api/core');
            await invoke('batch_apply_tags_doctor', {
              mp3Path,
              crateRaiz: selectedCrate || null,
              subcrate: selectedSubcrate || null,
              includeSubcrates,
              namingMode,
              renameFiles: renameFilesOnDisk,
              search: searchTerm || null
            });
          }
        } catch (e) {
          setIsBatchApplying(false);
          setBatchProgress(null);
          onAddLog(`❌ Erro ao disparar lote: ${e}`);
        }
      }
    });
  };

  // Mudança de Crate Raiz
  const handleCrateChange = (crateName: string) => {
    setSelectedCrate(crateName);
    setSelectedSubcrate(''); // Reseta subcrate
    loadScan(1, searchTerm, crateName, '', includeSubcrates);
  };

  // Mudança de Subcrate
  const handleSubcrateChange = (subPath: string) => {
    setSelectedSubcrate(subPath);
    loadScan(1, searchTerm, selectedCrate, subPath, includeSubcrates);
  };

  // Toggle incluir subcrates
  const handleToggleIncludeSubcrates = (inc: boolean) => {
    setIncludeSubcrates(inc);
    loadScan(1, searchTerm, selectedCrate, selectedSubcrate, inc);
  };

  // Toggle de seleção individual
  const toggleSelect = (id: string) => {
    setSelectedIds(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  // Toggle de todos da página
  const toggleSelectAll = () => {
    if (selectedIds.size === items.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(items.map(it => it.id)));
    }
  };

  // Revelar pasta ou arquivo diretamente no Finder
  const handleRevealFinder = async (caminho: string) => {
    if (onOpenFileInFinder) {
      onOpenFileInFinder(caminho);
    } else {
      const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
      if (isTauri) {
        try {
          const { invoke } = await import('@tauri-apps/api/core');
          await invoke('open_file_in_finder', { path: caminho });
          onAddLog(`🔍 Arquivo revelado no Finder: ${caminho.split('/').pop()}`);
        } catch (err) {
          onAddLog(`⚠️ Não foi possível revelar arquivo: ${err}`);
        }
      }
    }
  };

  // Contagem dinâmica e consistente de faixas que precisam de ajuste
  const dirtyCount = useMemo(() => items.filter(it => it.precisa_limpeza).length, [items]);
  const effectiveDirty = items.length > 0 ? dirtyCount : totalDirty;

  // Rótulo do botão em lote
  const batchButtonLabel = effectiveDirty === 0
    ? 'Tudo 100% Higienizado'
    : selectedSubcrate
      ? `⚡ Aplicar na Subcrate (${effectiveDirty.toLocaleString()})`
      : selectedCrate
        ? `⚡ Aplicar na Crate (${effectiveDirty.toLocaleString()})`
        : `⚡ Aplicar na Biblioteca (${effectiveDirty.toLocaleString()})`;

  return (
    <div className="bg-serato-dark border border-serato-cardBorder rounded-xl p-2 shadow-2xl flex flex-col h-full flex-1 overflow-hidden min-h-0 space-y-1.5 relative">
      
      {/* Barra Superior Unificada: Título, Contadores e Ações Principais (Compacta 34px) */}
      <div className="flex flex-wrap items-center justify-between pb-1 border-b border-serato-cardBorder shrink-0 gap-1.5">
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1.5">
            <Tag className="w-4 h-4 text-serato-cyan" />
            <h3 className="text-xs font-bold text-white tracking-tight">Tag Doctor</h3>
          </div>
          <span className="text-[10px] bg-serato-neonGreen/15 text-serato-neonGreen px-1.5 py-0.2 rounded font-mono hidden sm:inline-block border border-serato-neonGreen/30">
            100% Cues & Key
          </span>
          <div className="h-3 w-[1px] bg-serato-cardBorder hidden sm:block" />
          <div className="flex items-center gap-2 text-[11px] font-mono">
            <span className="text-slate-400">
              Escopo: <b className="text-serato-cyan">{totalFound.toLocaleString()}</b>
            </span>
            <span className="text-slate-400">
              Ajustes: <b className={effectiveDirty > 0 ? "text-amber-400 font-bold" : "text-emerald-400 font-bold"}>{effectiveDirty.toLocaleString()}</b>
            </span>
          </div>
        </div>

        <div className="flex items-center gap-1 flex-wrap">
          {/* Botão de Analisar */}
          <button
            type="button"
            onClick={() => loadScan(1, searchTerm, selectedCrate, selectedSubcrate, includeSubcrates)}
            disabled={isLoading || isApplying || isBatchApplying}
            className="flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-serato-card hover:bg-serato-cyan/20 text-serato-cyan border border-serato-cyan/40 transition disabled:opacity-40 cursor-pointer"
            title="Escanear e auditar tags ID3"
          >
            <RefreshCw className={`w-3 h-3 ${isLoading ? 'animate-spin' : ''}`} />
            <span>{isLoading ? 'Analisando...' : 'Escanear'}</span>
          </button>

          {/* Botão de Exportar Planilha CSV */}
          <button
            type="button"
            onClick={handleExportCsv}
            disabled={isLoading || items.length === 0}
            className="flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold bg-emerald-950/70 hover:bg-emerald-900/90 text-emerald-300 border border-emerald-700/60 transition disabled:opacity-40 cursor-pointer"
            title="Exportar faixas para planilha CSV com UTF-8"
          >
            <FileSpreadsheet className="w-3 h-3 text-emerald-400" />
            <span>Exportar CSV</span>
          </button>

          {/* Botão Auto-Completar */}
          <button
            type="button"
            onClick={handleEnrichArtists}
            disabled={isLoading || isApplying || isBatchApplying || isEnriching || items.length === 0}
            className={`flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold border transition cursor-pointer ${
              isEnriching
                ? 'bg-sky-950/90 text-sky-300 border-sky-500 animate-pulse'
                : 'bg-cyan-950/80 hover:bg-cyan-900 text-serato-cyan border-cyan-700/60 disabled:opacity-40'
            }`}
            title="Identifica artistas e títulos ausentes via MusicBrainz e base inteligente"
          >
            <Music className={`w-3 h-3 ${isEnriching ? 'animate-bounce text-sky-300' : 'text-serato-cyan'}`} />
            <span>
              {isEnriching
                ? `Auto-Completando... ${enrichProgress ? `${enrichProgress.percentual}%` : ''}`
                : 'Auto-Completar'}
            </span>
          </button>

          {/* Botão Aplicar Selecionadas */}
          <button
            type="button"
            onClick={handleApplyCleanPage}
            disabled={isLoading || isApplying || isBatchApplying || isEnriching || selectedIds.size === 0}
            className={`flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold border transition cursor-pointer ${
              isApplying
                ? 'bg-emerald-950/90 text-emerald-300 border-emerald-500 shadow-md animate-pulse'
                : 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-600 disabled:opacity-40'
            }`}
            title="Grava tags oficiais e renomeia apenas faixas selecionadas"
          >
            <Sparkles className={`w-3 h-3 ${isApplying ? 'animate-spin text-emerald-400' : 'text-serato-cyan'}`} />
            <span>
              {isApplying
                ? `Gravando... ${applyProgress ? `${applyProgress.percentual}%` : ''}`
                : `Aplicar Selecionadas (${selectedIds.size})`}
            </span>
          </button>

          {/* Botão Aplicar em Lote */}
          <button
            type="button"
            onClick={handleBatchApplyCrate}
            disabled={isLoading || isApplying || isBatchApplying || effectiveDirty === 0}
            className="flex items-center gap-1 px-2.5 py-0.5 rounded text-[11px] font-bold bg-gradient-to-r from-serato-orange via-amber-500 to-serato-gold hover:opacity-90 text-black shadow-md transition disabled:opacity-40 cursor-pointer"
            title="Processa e higieniza todas as faixas que precisam de ajuste de uma só vez"
          >
            <Zap className={`w-3 h-3 ${isBatchApplying ? 'animate-bounce' : ''}`} />
            <span>{isBatchApplying ? 'Processando Lote...' : batchButtonLabel}</span>
          </button>

          {/* Botão de Backup */}
          <button
            type="button"
            onClick={handleBackupDb}
            className="flex items-center gap-1 px-1.5 py-0.5 rounded text-[11px] font-medium bg-serato-card hover:bg-slate-700 text-slate-300 border border-serato-cardBorder transition cursor-pointer"
            title="Gera cópia de segurança do master.sqlite do Serato"
          >
            <ShieldCheck className="w-3 h-3 text-serato-neonGreen" />
            <span>{backupStatus || 'Backup'}</span>
          </button>

          {/* Botão Smart Fixes Rápidos */}
          <button
            type="button"
            onClick={() => setShowSmartFixes(prev => !prev)}
            className={`flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-semibold border transition cursor-pointer ${
              showSmartFixes
                ? 'bg-purple-950/80 text-purple-300 border-purple-500 shadow-sm'
                : 'bg-serato-card hover:bg-purple-950/40 text-purple-300 border-purple-800/60'
            }`}
            title="Abre o painel de ferramentas inteligentes de correção rápida (estilo Lexicon)"
          >
            <Wand2 className="w-3 h-3 text-purple-400" />
            <span>Smart Fixes</span>
          </button>
        </div>
      </div>

      {/* Painel Expansível de Smart Fixes Rápidos */}
      {showSmartFixes && (
        <div className="bg-purple-950/30 border border-purple-800/50 p-2 rounded-lg flex flex-col gap-1.5 shrink-0 text-xs animate-in fade-in duration-150">
          <div className="flex flex-wrap items-center gap-1.5">
            <div className="flex items-center gap-1 text-[11px] font-bold text-purple-300 mr-1">
              <Wand2 className="w-3.5 h-3.5 text-purple-400" />
              <span>Smart Fixes ({items.length.toLocaleString()} na biblioteca):</span>
            </div>

            {SMART_FIXES_LIST.map((fix) => {
              const isSelected = selectedSmartFixes.includes(fix.id);
              const isInPreview = smartFixPreview?.recipes?.includes(fix.id);
              const baseClasses = fix.variant === 'cyan'
                ? 'bg-cyan-950/80 hover:bg-cyan-900 text-serato-cyan border-cyan-800/80'
                : 'bg-slate-800 hover:bg-slate-700 text-slate-200 border-slate-700';
              return (
                <button
                  key={fix.id}
                  type="button"
                  onClick={() => handleToggleSmartFix(fix)}
                  onMouseEnter={() => setHoveredSmartFix(fix)}
                  onMouseLeave={() => setHoveredSmartFix(null)}
                  onFocus={() => setHoveredSmartFix(fix)}
                  onBlur={() => setHoveredSmartFix(null)}
                  disabled={isSmartFixRunning}
                  title={fix.description}
                  className={`px-2 py-0.5 border rounded text-[10px] font-medium transition cursor-pointer disabled:opacity-50 flex items-center gap-1 ${
                    isSelected || isInPreview
                      ? 'bg-purple-600/50 text-white border-purple-400 ring-1 ring-purple-400/70 shadow-sm'
                      : baseClasses
                  }`}
                >
                  <span className="text-[9px] opacity-80">{isSelected ? '☑' : '☐'}</span>
                  <span>{fix.icon ? `${fix.icon} ` : ''}{fix.shortLabel}</span>
                </button>
              );
            })}

            <div className="flex items-center gap-1 ml-1">
              <button
                type="button"
                onClick={() => setSelectedSmartFixes(STANDARD_SMART_FIX_PRESET)}
                disabled={isSmartFixRunning}
                className="px-2 py-0.5 bg-slate-900 hover:bg-slate-800 text-purple-300 border border-purple-700/60 rounded text-[10px] font-semibold transition cursor-pointer"
                title="Seleciona os 6 filtros essenciais de higienização em lote"
              >
                ✨ Padrão
              </button>
              {selectedSmartFixes.length > 0 && (
                <>
                  <button
                    type="button"
                    onClick={() => handlePreviewSmartFixes(selectedSmartFixes, smartFixParam || undefined)}
                    disabled={isSmartFixRunning}
                    className="px-2.5 py-0.5 bg-purple-600 hover:bg-purple-500 text-white rounded text-[10px] font-bold transition cursor-pointer shadow-sm disabled:opacity-50"
                  >
                    {isSmartFixRunning ? '⏳ Analisando...' : `⚡ Analisar (${selectedSmartFixes.length})`}
                  </button>
                  <button
                    type="button"
                    onClick={() => { setSelectedSmartFixes([]); setSmartFixParam(''); }}
                    disabled={isSmartFixRunning}
                    className="px-1.5 py-0.5 bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 rounded text-[10px] transition cursor-pointer"
                    title="Limpar seleção de filtros"
                  >
                    Limpar
                  </button>
                </>
              )}
            </div>

            {undoStatus && (
              <button
                type="button"
                onClick={handleUndoSmartFix}
                className="ml-auto px-2 py-0.5 bg-amber-500/20 hover:bg-amber-500/30 text-amber-300 border border-amber-500/50 rounded text-[10px] font-bold transition cursor-pointer flex items-center gap-1"
              >
                <Undo2 className="w-3 h-3 text-amber-400" />
                <span>{undoStatus}</span>
              </button>
            )}
          </div>

          {/* Descritivo dinâmico do botão + Barra de Decisão das faixas identificadas */}
          <div className="flex flex-wrap items-center justify-between gap-2 px-2 py-1 rounded bg-slate-950/60 border border-purple-900/50 text-[11px]">
            <div className="flex items-center gap-1.5 text-slate-300 min-w-0">
              <HelpCircle className="w-3.5 h-3.5 text-purple-400 shrink-0" />
              {hoveredSmartFix ? (
                <span className="truncate">
                  <strong className="text-purple-300">{hoveredSmartFix.icon} {hoveredSmartFix.title}:</strong>{' '}
                  {hoveredSmartFix.description}
                </span>
              ) : smartFixPreview ? (
                <span className="truncate">
                  <strong className="text-emerald-300">🎯 {smartFixPreview.matches.size} faixa(s) identificada(s)</strong> para{' '}
                  <strong className="text-purple-300">{smartFixPreview.label}</strong> — {smartFixPreview.description}
                </span>
              ) : (
                <span className="text-slate-400 truncate">
                  Passe o mouse sobre um botão para ver o que ele executa na biblioteca, ou clique para listar abaixo as faixas que precisam da correção.
                </span>
              )}
            </div>

            {smartFixPreview && (
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  onClick={handleExecuteSmartFixPreview}
                  disabled={isSmartFixRunning || selectedIds.size === 0}
                  className="px-2.5 py-0.5 rounded bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-[10px] transition cursor-pointer disabled:opacity-40"
                >
                  ✅ Aplicar nas Selecionadas ({items.filter(it => smartFixPreview.matches.has(it.caminho) && selectedIds.has(it.id)).length})
                </button>
                <button
                  type="button"
                  onClick={handleCancelSmartFixPreview}
                  disabled={isSmartFixRunning}
                  className="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-300 border border-slate-700 text-[10px] font-medium transition cursor-pointer"
                >
                  ✖️ Voltar à Biblioteca
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Barra Integrada Compacta de Filtros, Nomenclatura, Busca e Seleção (Linha Única) */}
      <div className="bg-serato-header/50 border border-serato-cardBorder p-1 rounded-lg flex flex-wrap items-center justify-between gap-1.5 shrink-0 text-xs">
        <div className="flex items-center gap-1.5 flex-wrap">
          {/* Seletor Crate */}
          <div className="flex items-center gap-1">
            <FolderTree className="w-3.5 h-3.5 text-serato-orange shrink-0" />
            <select
              value={selectedCrate}
              onChange={(e) => handleCrateChange(e.target.value)}
              disabled={isLoading || isBatchApplying}
              className="bg-serato-dark border border-serato-cardBorder text-slate-200 text-xs font-semibold rounded px-1.5 py-0.5 focus:outline-none focus:border-serato-orange cursor-pointer max-w-[180px]"
            >
              <option value="">📁 Todas as Crates ({totalLibraryCount > 0 ? `${totalLibraryCount.toLocaleString()} faixas` : 'Biblioteca'})</option>
              {cratesList.map(c => (
                <option key={c.nome} value={c.nome}>
                  📁 {c.nome} ({c.total.toLocaleString()})
                </option>
              ))}
            </select>
          </div>

          {/* Seletor Subcrate */}
          {selectedCrate && activeCrateData && activeCrateData.subcrates.length > 0 && (
            <select
              value={selectedSubcrate}
              onChange={(e) => handleSubcrateChange(e.target.value)}
              disabled={isLoading || isBatchApplying}
              className="bg-serato-dark border border-serato-cardBorder text-serato-cyan text-xs font-semibold rounded px-1.5 py-0.5 focus:outline-none focus:border-serato-cyan cursor-pointer max-w-[150px]"
            >
              <option value="">↳ Todas Subcrates ({activeCrateData.total.toLocaleString()})</option>
              {activeCrateData.subcrates.map(sub => (
                <option key={sub.caminho_rel} value={sub.caminho_rel}>
                  ↳ {sub.nome} ({sub.total})
                </option>
              ))}
            </select>
          )}

          {/* Formato do Nome */}
          <div className="flex items-center gap-1">
            <Disc3 className="w-3.5 h-3.5 text-serato-cyan shrink-0" />
            <select
              value={namingMode}
              onChange={(e) => {
                const newMode = e.target.value as 'full' | 'crate' | 'dj';
                setNamingMode(newMode);
                loadScan(1, searchTerm, selectedCrate, selectedSubcrate, includeSubcrates, newMode);
              }}
              className="bg-serato-dark border border-serato-cardBorder text-serato-cyan text-xs font-semibold rounded px-1.5 py-0.5 focus:outline-none cursor-pointer max-w-[180px]"
            >
              <option value="crate">📂 Artista - Título - Crate</option>
              <option value="full">🌟 Artista - Título - Álbum - Crate</option>
              <option value="dj">🎵 Artista - Título Clássico</option>
            </select>
          </div>

          {/* Checkbox Renomear HD */}
          <label className={`flex items-center gap-1 text-[11px] px-1.5 py-0.5 rounded border transition-all cursor-pointer ${
            renameFilesOnDisk 
              ? 'bg-serato-cyan/15 border-serato-cyan/40 text-serato-cyan font-medium' 
              : 'bg-slate-800/40 border-slate-700 text-slate-400'
          }`}>
            <input
              type="checkbox"
              checked={renameFilesOnDisk}
              onChange={(e) => setRenameFilesOnDisk(e.target.checked)}
              className="rounded border-slate-700 bg-serato-dark text-serato-cyan focus:ring-0 w-3 h-3"
            />
            <span>Renomear no HD</span>
          </label>

          {/* Busca Rápida */}
          <div className="relative w-40 sm:w-48">
            <Search className="w-3 h-3 text-serato-muted absolute left-2 top-1.5" />
            <input
              type="text"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && loadScan(1, searchTerm, selectedCrate, selectedSubcrate, includeSubcrates)}
              placeholder="Filtrar por nome..."
              className="w-full pl-6 pr-2 py-0.5 text-xs bg-serato-dark border border-serato-cardBorder rounded text-slate-200 placeholder-serato-muted focus:outline-none focus:border-serato-cyan"
            />
          </div>
        </div>

        {/* Pílulas de Status e Seleção Rápida */}
        <div className="flex items-center gap-1 text-xs flex-wrap">
          <div className="flex items-center bg-serato-dark/80 p-0.5 rounded border border-serato-cardBorder text-[11px]">
            <button
              type="button"
              onClick={() => setStatusFilter('all')}
              className={`px-1.5 py-0.2 rounded font-semibold transition cursor-pointer ${
                statusFilter === 'all'
                  ? 'bg-serato-card text-white shadow-sm border border-serato-cardBorder'
                  : 'text-slate-400 hover:text-slate-200'
              }`}
            >
              Todas ({items.length})
            </button>
            <button
              type="button"
              onClick={() => setStatusFilter('dirty')}
              className={`px-1.5 py-0.2 rounded font-semibold transition cursor-pointer flex items-center gap-1 ${
                statusFilter === 'dirty'
                  ? 'bg-amber-950/40 text-amber-300 shadow-sm border border-amber-600/50'
                  : 'text-slate-400 hover:text-amber-400'
              }`}
            >
              <span className="w-1.5 h-1.5 rounded-full bg-serato-gold inline-block"></span>
              Para Ajustar ({dirtyCount})
            </button>
            <button
              type="button"
              onClick={() => setStatusFilter('clean')}
              className={`px-1.5 py-0.2 rounded font-semibold transition cursor-pointer flex items-center gap-1 ${
                statusFilter === 'clean'
                  ? 'bg-emerald-950/40 text-emerald-300 shadow-sm border border-emerald-600/50'
                  : 'text-slate-400 hover:text-emerald-400'
              }`}
            >
              <span className="w-1.5 h-1.5 rounded-full bg-serato-neonGreen inline-block"></span>
              Limpas ({items.length - dirtyCount})
            </button>
          </div>

          <button
            type="button"
            onClick={handleSelectAllDisplayed}
            className="flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-serato-dark hover:bg-slate-800 text-slate-300 border border-serato-cardBorder cursor-pointer transition text-[10px]"
            title="Seleciona todas as faixas exibidas"
          >
            <CheckSquare className="w-3 h-3 text-serato-cyan" />
            <span>Tudo ({filteredAndSortedItems.length})</span>
          </button>

          <button
            type="button"
            onClick={handleSelectOnlyPending}
            className="flex items-center gap-0.5 px-1.5 py-0.5 rounded bg-serato-dark hover:bg-slate-800 text-amber-300 border border-amber-600/40 cursor-pointer transition text-[10px]"
            title="Seleciona apenas as faixas que precisam de ajuste"
          >
            <Sparkles className="w-3 h-3 text-serato-gold" />
            <span>Pendentes ({filteredAndSortedItems.filter(it => it.precisa_limpeza).length})</span>
          </button>

          {selectedIds.size > 0 && (
            <button
              type="button"
              onClick={handleDeselectAll}
              className="flex items-center gap-0.5 px-1.5 py-0.5 rounded text-slate-400 hover:text-slate-200 cursor-pointer transition text-[10px]"
            >
              <Square className="w-3 h-3" />
              <span>Desmarcar ({selectedIds.size})</span>
            </button>
          )}

          <span className="text-[10px] font-mono text-serato-cyan ml-1">
            {selectedIds.size} selecionada(s)
          </span>
        </div>
      </div>

      {/* Barra de Progresso Slim em Linha Única (22px de altura) */}
      {(isLoading || isBatchApplying || isApplying || isEnriching) && (
        <div className="bg-slate-900 border border-serato-cyan/50 px-2 py-0.5 rounded shadow flex items-center justify-between gap-2 shrink-0 animate-in fade-in duration-100 text-[11px]">
          <div className="flex items-center gap-1.5 truncate max-w-[65%]">
            {isLoading && (
              <>
                <RefreshCw className="w-3 h-3 text-serato-cyan animate-spin shrink-0" />
                <span className="text-serato-cyan font-bold truncate">Varrendo disco:</span>
                <span className="text-slate-400 truncate text-[10px]">{scanProgress?.faixa}</span>
              </>
            )}
            {isBatchApplying && (
              <>
                <Zap className="w-3 h-3 text-serato-orange animate-bounce shrink-0" />
                <span className="text-serato-orange font-bold truncate">Higienizando em lote:</span>
                <span className="text-slate-300 truncate text-[10px]">{batchProgress?.faixa_atual || 'Processando...'}</span>
              </>
            )}
            {isApplying && (
              <>
                <Sparkles className="w-3 h-3 text-emerald-400 animate-spin shrink-0" />
                <span className="text-emerald-400 font-bold truncate">Gravando tags:</span>
                <span className="text-slate-300 truncate text-[10px]">{applyProgress?.faixa_atual || 'Gravando...'}</span>
              </>
            )}
            {isEnriching && (
              <>
                <Music className="w-3 h-3 text-sky-400 animate-bounce shrink-0" />
                <span className="text-sky-400 font-bold truncate">Auto-completando:</span>
                <span className="text-slate-300 truncate text-[10px]">{enrichProgress?.faixa_atual || 'Consultando catálogo...'}</span>
              </>
            )}
          </div>

          <div className="flex items-center gap-2 shrink-0 font-mono text-[10px]">
            {isLoading && scanProgress && (
              <span className="text-serato-cyan font-bold">{scanProgress.percentual}% ({scanProgress.processados.toLocaleString()}/{scanProgress.total.toLocaleString()})</span>
            )}
            {isBatchApplying && batchProgress && (
              <span className="text-serato-gold font-bold">{batchProgress.percentual}% ({batchProgress.processados.toLocaleString()}/{batchProgress.total.toLocaleString()}) • ✅ {batchProgress.atualizados}</span>
            )}
            {isApplying && applyProgress && (
              <span className="text-emerald-300 font-bold">{applyProgress.percentual}% ({applyProgress.processados.toLocaleString()}/{applyProgress.total.toLocaleString()}) • ✅ {applyProgress.atualizados}</span>
            )}
            {isEnriching && enrichProgress && (
              <span className="text-sky-300 font-bold">{enrichProgress.percentual}% ({enrichProgress.processados.toLocaleString()}/{enrichProgress.total.toLocaleString()}) • ✨ {enrichProgress.enriquecidos}</span>
            )}

            <div className="w-20 bg-slate-950 rounded-full h-1.5 overflow-hidden ml-1">
              <div
                className={`h-full transition-all duration-150 rounded-full ${
                  isBatchApplying
                    ? 'bg-gradient-to-r from-serato-cyan via-amber-400 to-serato-orange'
                    : isApplying
                      ? 'bg-gradient-to-r from-emerald-500 to-cyan-400'
                      : isEnriching
                        ? 'bg-gradient-to-r from-sky-500 via-indigo-500 to-purple-500'
                        : 'bg-gradient-to-r from-serato-cyan to-blue-500'
                }`}
                style={{
                  width: `${Math.min(100, Math.max(1, 
                    isBatchApplying && batchProgress ? batchProgress.percentual :
                    isApplying && applyProgress ? applyProgress.percentual :
                    isEnriching && enrichProgress ? enrichProgress.percentual :
                    scanProgress ? scanProgress.percentual : 100
                  ))}%`
                }}
              />
            </div>
          </div>
        </div>
      )}

      {/* Tabela De / Para (Antes vs Depois) */}
      <div className="flex-1 border border-serato-cardBorder rounded-lg overflow-hidden flex flex-col min-h-0 bg-serato-card/20">
        <div 
          className="overflow-y-auto flex-1"
          onScroll={(e) => {
            const el = e.currentTarget;
            if (el.scrollTop + el.clientHeight >= el.scrollHeight - 350) {
              if (visibleCount < filteredAndSortedItems.length) {
                setVisibleCount(prev => Math.min(prev + 100, filteredAndSortedItems.length));
              }
            }
          }}
        >
          <table className="w-full text-left text-xs">
            <thead className="bg-serato-header text-serato-muted font-mono uppercase text-[10px] border-b border-serato-cardBorder sticky top-0 z-10 select-none">
              <tr>
                <th className="py-2.5 px-3 w-8 text-center">
                  <input
                    type="checkbox"
                    checked={filteredAndSortedItems.length > 0 && selectedIds.size === filteredAndSortedItems.length}
                    onChange={() => {
                      if (selectedIds.size === filteredAndSortedItems.length) {
                        setSelectedIds(new Set());
                      } else {
                        setSelectedIds(new Set(filteredAndSortedItems.map(it => it.id)));
                      }
                    }}
                    className="rounded border-slate-700 bg-serato-dark text-serato-cyan focus:ring-0 cursor-pointer"
                  />
                </th>

                <th 
                  onClick={() => handleSort('arquivo')} 
                  className="py-2.5 px-3 cursor-pointer hover:text-white transition"
                  title="Clique para ordenar por nome do arquivo no disco"
                >
                  <div className="flex items-center gap-1.5">
                    <span>Como Está no Disco (Original)</span>
                    {sortField === 'arquivo' ? (
                      sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-serato-cyan" /> : <ArrowDown className="w-3 h-3 text-serato-cyan" />
                    ) : (
                      <ArrowUpDown className="w-3 h-3 opacity-30" />
                    )}
                  </div>
                </th>

                <th 
                  onClick={() => handleSort('crate')} 
                  className="py-2.5 px-3 w-40 cursor-pointer hover:text-white transition"
                  title="Clique para ordenar por Crate / Pasta"
                >
                  <div className="flex items-center gap-1.5">
                    <span>Crate / Pasta Raiz</span>
                    {sortField === 'crate' ? (
                      sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-serato-cyan" /> : <ArrowDown className="w-3 h-3 text-serato-cyan" />
                    ) : (
                      <ArrowUpDown className="w-3 h-3 opacity-30" />
                    )}
                  </div>
                </th>

                <th className="py-2.5 px-3 w-6 text-center"></th>

                <th 
                  onClick={() => handleSort('tag')} 
                  className="py-2.5 px-3 cursor-pointer hover:text-white transition"
                  title="Clique para ordenar por Artista & Título Sugerido"
                >
                  <div className="flex items-center gap-1.5">
                    <span>Tags Oficiais & Nome Sugerido</span>
                    {sortField === 'tag' ? (
                      sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-serato-cyan" /> : <ArrowDown className="w-3 h-3 text-serato-cyan" />
                    ) : (
                      <ArrowUpDown className="w-3 h-3 opacity-30" />
                    )}
                  </div>
                </th>

                <th 
                  onClick={() => handleSort('bpm')} 
                  className="py-2.5 px-3 w-28 text-center cursor-pointer hover:text-white transition"
                  title="Clique para ordenar por BPM"
                >
                  <div className="flex items-center justify-center gap-1.5">
                    <span>BPM & Tom</span>
                    {sortField === 'bpm' ? (
                      sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-serato-cyan" /> : <ArrowDown className="w-3 h-3 text-serato-cyan" />
                    ) : (
                      <ArrowUpDown className="w-3 h-3 opacity-30" />
                    )}
                  </div>
                </th>

                <th 
                  onClick={() => handleSort('status')} 
                  className="py-2.5 px-3 w-20 text-center cursor-pointer hover:text-white transition"
                  title="Clique para ordenar por Status (Ajustar primeiro ou Limpo primeiro)"
                >
                  <div className="flex items-center justify-center gap-1.5">
                    <span>Status</span>
                    {sortField === 'status' ? (
                      sortOrder === 'asc' ? <ArrowUp className="w-3 h-3 text-serato-cyan" /> : <ArrowDown className="w-3 h-3 text-serato-cyan" />
                    ) : (
                      <ArrowUpDown className="w-3 h-3 opacity-30" />
                    )}
                  </div>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-serato-cardBorder/40 font-mono text-[11px]">
              {filteredAndSortedItems.length === 0 ? (
                <tr>
                  <td colSpan={7} className="text-center py-12 text-slate-500 font-sans">
                    <Music className="w-8 h-8 opacity-20 text-serato-cyan mx-auto mb-2" />
                    <p className="font-semibold text-slate-400">Nenhuma faixa encontrada com os filtros atuais.</p>
                    <p className="text-xs text-slate-600 mt-1">Experimente alternar o filtro de status ou a busca por texto.</p>
                  </td>
                </tr>
              ) : (
                visibleItems.map((item) => {
                  const isSelected = selectedIds.has(item.id);
                  const suggestedFileName = getSuggestedName(item, namingMode);
                  const sfMatch = smartFixPreview?.matches.get(item.caminho);
                  const displayArtist = sfMatch ? sfMatch.proposto.artista : item.artista_sugerido;
                  const displayTitle = sfMatch ? sfMatch.proposto.titulo : item.titulo_sugerido;

                  return (
                    <tr
                      key={item.id}
                      className={`hover:bg-white/[0.03] transition ${isSelected ? 'bg-cyan-950/10' : ''}`}
                    >
                      {/* Checkbox */}
                      <td className="py-2 px-3 text-center">
                        <input
                          type="checkbox"
                          checked={isSelected}
                          onChange={() => toggleSelect(item.id)}
                          className="rounded border-slate-700 bg-serato-dark text-serato-cyan focus:ring-0"
                        />
                      </td>

                      {/* Como Está Agora */}
                      <td className="py-2 px-3">
                        <div className="font-sans font-medium text-slate-300 truncate max-w-[260px] flex items-center gap-1.5" title={item.arquivo_atual}>
                          <span className="truncate">{item.arquivo_atual}</span>
                          {item.sound_copies_count && item.sound_copies_count > 1 && (
                            <span 
                              className="px-1.5 py-0.2 rounded text-[9px] font-bold bg-amber-950/80 text-amber-300 border border-amber-700/50 shrink-0 cursor-help"
                              title={`🧬 Sound Seal: ${item.sound_copies_count} cópias com áudio idêntico no HD\nExemplo: ${item.twin_sample_fn || ''}`}
                            >
                              {item.sound_copies_count} cópias
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-slate-500 truncate max-w-[260px]">
                          Art: {item.artista_atual || '—'} | Tit: {item.titulo_atual || '—'}
                        </div>
                      </td>

                      {/* Crate / Pasta Raiz com Link Direto para o Finder */}
                      <td className="py-2 px-3">
                        <button
                          type="button"
                          onClick={() => handleRevealFinder(item.caminho)}
                          className="flex items-center gap-1.5 group cursor-pointer text-left hover:opacity-90 transition p-0.5 rounded focus:outline-none"
                          title={`📂 Revelar no Finder:\n${item.caminho}`}
                        >
                          <Folder className="w-3.5 h-3.5 text-serato-orange shrink-0 group-hover:scale-110 transition-transform group-hover:text-amber-400" />
                          <span className="font-sans font-semibold text-slate-200 text-xs px-2 py-0.5 rounded bg-serato-card border border-serato-cardBorder group-hover:border-serato-orange/60 group-hover:text-white transition truncate max-w-[130px] underline decoration-slate-600/60 group-hover:decoration-serato-orange">
                            {item.crate_completa || item.crate_raiz || 'Geral'}
                          </span>
                        </button>
                      </td>

                      {/* Seta indicadora */}
                      <td className="py-2 px-3 text-center text-serato-cyan">
                        <ArrowRight className="w-3.5 h-3.5 mx-auto opacity-70" aria-hidden="true" />
                      </td>

                      {/* Como Vai Ficar (Com Visualizador Diff Antes vs Depois) */}
                      <td className="py-2 px-3">
                        <div className="font-sans font-semibold text-white flex items-center gap-1.5 truncate max-w-[340px]">
                          {item.sha_verified && (
                            <span
                              className="px-1.5 py-0.2 rounded text-[9px] font-bold bg-cyan-950/90 text-serato-cyan border border-serato-cyan/50 shrink-0 flex items-center gap-1 cursor-help"
                              title={item.sha_origem || (item.sound_copies_count && item.sound_copies_count > 1 ? `Identidade acústica confirmada por SHA-256 (Gêmeo: ${item.twin_sample_fn || 'áudio gêmeo'})` : 'Assinatura acústica SHA-256 confirmada no banco')}
                            >
                              🧬 SHA
                            </span>
                          )}
                          {displayArtist ? (
                            <>
                              <span className="text-serato-cyan font-bold">{displayArtist}</span>
                              <span className="text-slate-500">-</span>
                            </>
                          ) : (
                            <span className="text-slate-400 italic text-[10px] bg-slate-800/80 px-1.5 py-0.5 rounded border border-slate-700/60 shrink-0">
                              (Sem Artista)
                            </span>
                          )}
                          <span className="text-emerald-300 font-semibold">{displayTitle}</span>
                          {sfMatch && sfMatch.proposto.remixer && sfMatch.proposto.remixer !== sfMatch.antigo.remixer && (
                            <span className="text-purple-300 text-[10px] bg-purple-950/60 px-1.5 py-0.2 rounded border border-purple-700/50 shrink-0">
                              Remixer: {sfMatch.proposto.remixer}
                            </span>
                          )}
                          {sfMatch && sfMatch.proposto.genero && sfMatch.proposto.genero !== sfMatch.antigo.genero && (
                            <span className="text-cyan-300 text-[10px] bg-cyan-950/60 px-1.5 py-0.2 rounded border border-cyan-700/50 shrink-0">
                              Gênero: {sfMatch.proposto.genero}
                            </span>
                          )}
                          {!sfMatch && item.album_sugerido && (
                            <>
                              <span className="text-slate-500">-</span>
                              <span className="text-slate-400 text-[10px] italic">[{item.album_sugerido}]</span>
                            </>
                          )}
                        </div>
                        <div className="text-[10px] text-serato-gold truncate max-w-[340px] flex items-center gap-1.5">
                          {sfMatch ? (
                            <>
                              <span className="text-[9px] px-1 py-0.1 bg-purple-950/80 text-purple-300 border border-purple-700/60 rounded font-sans font-bold shrink-0">
                                Smart Fix
                              </span>
                              {sfMatch.arquivo_proposto && sfMatch.arquivo_proposto !== sfMatch.arquivo_atual ? (
                                <span className="font-mono text-emerald-300 font-semibold truncate">
                                  Novo: {sfMatch.arquivo_proposto}
                                </span>
                              ) : (
                                <span className="font-mono text-slate-400 truncate">
                                  Antes: {sfMatch.antigo.artista || '—'} - {sfMatch.antigo.titulo || '—'}
                                </span>
                              )}
                            </>
                          ) : (
                            <>
                              <span className="text-slate-400 font-sans">Novo:</span>
                              <span className="font-mono text-emerald-300 font-semibold truncate">{suggestedFileName}</span>
                              {item.precisa_limpeza && (
                                <span className="text-[9px] px-1 py-0.1 bg-emerald-950/80 text-emerald-400 border border-emerald-700/60 rounded font-sans font-bold shrink-0">
                                  Diff Limpo
                                </span>
                              )}
                            </>
                          )}
                        </div>
                      </td>

                      {/* BPM & Key */}
                      <td className="py-2 px-3 text-center">
                        <div className="flex items-center justify-center gap-1.5">
                          {item.bpm && (
                            <span className="text-[10px] px-1.5 py-0.2 rounded bg-serato-dark text-slate-300 border border-white/10 font-bold">
                              {Math.round(parseFloat(item.bpm))} BPM
                            </span>
                          )}
                          {item.key && (
                            <span className="text-[10px] px-1.5 py-0.2 rounded bg-cyan-950/60 text-serato-cyan border border-cyan-800/40 font-bold">
                              {item.key}
                            </span>
                          )}
                          {!item.bpm && !item.key && (
                            <span className="text-[10px] text-slate-600">—</span>
                          )}
                        </div>
                      </td>

                      {/* Status & Player */}
                      <td className="py-2 px-3 text-center">
                        <div className="flex items-center justify-center gap-1.5">
                          <div className="flex flex-col items-center gap-1">
                            {item.precisa_limpeza ? (
                              <span className="text-[10px] px-2 py-0.5 rounded-full bg-serato-gold/20 text-serato-gold border border-serato-gold/30 font-bold">
                                Ajustar
                              </span>
                            ) : (
                              <span className="text-[10px] px-2 py-0.5 rounded-full bg-serato-neonGreen/20 text-serato-neonGreen border border-serato-neonGreen/30 font-bold">
                                Limpo
                              </span>
                            )}
                            {item.duplicata_hd && (
                              <span className="text-[9px] px-1.5 py-0.2 rounded bg-amber-950/60 text-amber-300 border border-amber-800/50" title="Já existe outro arquivo no disco com o nome limpo pretendido. Trata-se de uma duplicata no disco.">
                                ⚠️ Duplicata HD
                              </span>
                            )}
                          </div>
                          {onPlayTrack && item.caminho && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onPlayTrack({
                                  caminho: item.caminho,
                                  nome: item.arquivo_atual,
                                  artista: item.artista_atual || item.artista_sugerido,
                                  titulo: item.titulo_atual || item.titulo_sugerido,
                                  bpm: item.bpm ? (isNaN(parseFloat(item.bpm)) ? undefined : parseFloat(item.bpm)) : undefined
                                });
                              }}
                              className="p-1 rounded bg-serato-dark hover:bg-slate-700 text-serato-gold hover:text-white transition cursor-pointer shrink-0"
                              title="Tocar no Player nativo"
                            >
                              <Play className="w-3.5 h-3.5 fill-current" aria-hidden="true" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}

              {/* Gatilho de rolagem contínua sem travar o DOM */}
              {visibleCount < filteredAndSortedItems.length && (
                <tr>
                  <td colSpan={7} className="text-center py-3 bg-serato-dark/40 border-t border-serato-cardBorder">
                    <button
                      type="button"
                      onClick={() => {
                        setVisibleCount(prev => {
                          const next = Math.min(prev + 200, filteredAndSortedItems.length);
                          if (next < filteredAndSortedItems.length) {
                            document.getElementById('scroller')?.scrollIntoView({ behavior: 'smooth' });
                          }
                          return next;
                        });
                      }}
                      className="px-3 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-serato-cyan border border-slate-700 font-medium cursor-pointer transition shadow-sm"
                    >
                      ⬇️ Carregar mais faixas (+200) ou continue rolando a tela... (exibindo {visibleItems.length.toLocaleString()} de {filteredAndSortedItems.length.toLocaleString()})
                    </button>
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Rodapé da Lista Contínua (Sem Abas de 50) */}
        <div className="bg-serato-header px-4 py-2.5 border-t border-serato-cardBorder flex items-center justify-between text-xs text-serato-muted shrink-0 font-mono">
          <div className="flex items-center gap-2">
            <span>Exibindo <b className="text-white">{visibleItems.length.toLocaleString()}</b> de <b className="text-white">{filteredAndSortedItems.length.toLocaleString()}</b> faixas na lista contínua</span>
            {effectiveDirty > 0 && (
              <span className="text-amber-400 bg-amber-950/40 px-2 py-0.5 rounded border border-amber-800/40 font-semibold text-[11px]">
                ⚠️ {effectiveDirty.toLocaleString()} precisam de ajuste no escopo total
              </span>
            )}
          </div>

          <div className="flex items-center gap-3">
            <span className="text-serato-cyan font-bold">
              {selectedIds.size > 0 ? `☑️ ${selectedIds.size.toLocaleString()} faixa(s) selecionada(s)` : 'Nenhuma selecionada'}
            </span>
          </div>
        </div>
      </div>

      {/* Modal para Remoção de Texto Comum Customizado */}
      {commonTextModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-sm p-4 animate-in fade-in duration-150">
          <div className="bg-serato-dark border border-serato-cardBorder rounded-xl shadow-2xl p-5 max-w-md w-full space-y-4">
            <div className="flex items-center gap-2 text-serato-cyan border-b border-serato-cardBorder pb-2">
              <Scissors className="w-5 h-5 text-serato-cyan" />
              <h3 className="text-sm font-bold text-white">Remover Texto Comum (Smart Fix)</h3>
            </div>
            <p className="text-xs text-slate-300">
              Digite uma palavra, frase ou padrão de texto que deseja remover dos títulos e artistas das faixas selecionadas:
            </p>
            <input
              type="text"
              value={commonTextInput}
              onChange={(e) => setCommonTextInput(e.target.value)}
              placeholder="Ex: [DJ Pack], - www.site.com, Exclusivo"
              autoFocus
              className="w-full bg-black/60 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-serato-cyan"
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleConfirmRemoveCommonText();
                if (e.key === 'Escape') setCommonTextModalOpen(false);
              }}
            />
            <div className="flex items-center justify-end gap-2 pt-2 border-t border-serato-cardBorder">
              <button
                type="button"
                onClick={() => setCommonTextModalOpen(false)}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-300 transition cursor-pointer"
              >
                Cancelar
              </button>
              <button
                type="button"
                onClick={handleConfirmRemoveCommonText}
                disabled={!commonTextInput.trim()}
                className="px-3.5 py-1.5 rounded-lg text-xs font-bold bg-serato-cyan hover:bg-serato-cyan/80 text-black transition cursor-pointer disabled:opacity-40"
              >
                Remover Texto
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Modal de Confirmação em Tela Integrado */}
      <ConfirmModal
        isOpen={modalConfig.isOpen}
        title={modalConfig.title}
        message={modalConfig.message}
        confirmText={modalConfig.confirmText}
        variant={modalConfig.variant}
        onConfirm={modalConfig.onConfirm}
        onCancel={() => setModalConfig(prev => ({ ...prev, isOpen: false }))}
      />
    </div>
  );
};
// git-hash-salt: 1

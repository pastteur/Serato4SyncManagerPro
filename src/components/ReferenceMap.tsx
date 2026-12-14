import React, { useCallback, useMemo, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  FolderGit2,
  FolderSearch,
  HardDrive,
  Link2,
  Play,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Unlink,
  Wand2,
} from 'lucide-react';
import { ConfirmModal } from './ConfirmModal';
import { PlayingTrackInfo } from './AudioPlayerBar';

const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
async function tauriInvoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  if (!isTauri) {
    throw new Error('Disponível apenas no aplicativo desktop Tauri.');
  }
  const { invoke } = await import('@tauri-apps/api/core');
  return invoke<T>(cmd, args);
}

export interface ReferenceItem {
  rel_path: string;
  abs_path: string;
  filename: string;
  root_folder: string;
  exists: boolean;
  in_official_dir: boolean;
  is_external_volume: boolean;
  is_backup_pattern: boolean;
  status: 'official' | 'outside_official' | 'missing';
  size_bytes: number;
  crates: string[];
  crate_count: number;
  in_database_v2: boolean;
  proposed_path?: string;
  confidence?: number;
  reason?: string;
}

interface RootFolderStat {
  root_folder: string;
  total: number;
  outside_official: number;
  missing: number;
  official: number;
}

interface CrateStat {
  name: string;
  count: number;
}

interface ScanSummary {
  total_refs: number;
  official_count: number;
  outside_official_count: number;
  missing_count: number;
  external_volume_count: number;
  backup_pattern_count: number;
  crates_scanned: number;
}

interface PrefixPreviewResult {
  total_matched: number;
  found_count: number;
  missing_at_target_count: number;
  items: {
    rel_path: string;
    current_abs_path: string;
    proposed_path: string;
    exists_at_target: boolean;
    crates: string[];
  }[];
}

interface ReferenceMapProps {
  mp3Path: string;
  seratoPath: string;
  onAddLog?: (message: string, type?: 'info' | 'success' | 'warning' | 'error') => void;
  onOpenFileInFinder?: (path: string) => void;
  onPlayTrack?: (track: PlayingTrackInfo) => void;
}

type StatusFilter =
  | 'all'
  | 'outside_official'
  | 'external_volume'
  | 'backup_pattern'
  | 'missing'
  | 'with_proposal'
  | 'official';

function formatBytes(bytes: number): string {
  if (!bytes) return '—';
  const mb = bytes / (1024 * 1024);
  return `${mb.toFixed(1)} MB`;
}

export const ReferenceMap: React.FC<ReferenceMapProps> = ({
  mp3Path,
  seratoPath,
  onAddLog,
  onOpenFileInFinder,
  onPlayTrack,
}) => {
  const [loading, setLoading] = useState(false);
  const [proposing, setProposing] = useState(false);
  const [applying, setApplying] = useState(false);

  const [summary, setSummary] = useState<ScanSummary | null>(null);
  const [items, setItems] = useState<ReferenceItem[]>([]);
  const [rootFolders, setRootFolders] = useState<RootFolderStat[]>([]);
  const [crates, setCrates] = useState<CrateStat[]>([]);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error' | 'info'; text: string } | null>(null);

  // Filtros
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('outside_official');
  const [rootFilter, setRootFilter] = useState<string>('ALL');
  const [crateFilter, setCrateFilter] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [visibleLimit, setVisibleLimit] = useState(150);

  // Seleção em lote
  const [selectedPaths, setSelectedPaths] = useState<Set<string>>(new Set());

  // Remapeamento por prefixo
  const [showPrefixPanel, setShowPrefixPanel] = useState(false);
  const [oldPrefix, setOldPrefix] = useState('');
  const [newPrefix, setNewPrefix] = useState('');
  const [prefixPreview, setPrefixPreview] = useState<PrefixPreviewResult | null>(null);

  // Modal de confirmação
  const [confirmState, setConfirmState] = useState<{
    isOpen: boolean;
    title: string;
    message: string;
    detail?: string;
    variant: 'danger' | 'warning' | 'info' | 'success';
    confirmText: string;
    onConfirm: () => void;
  }>({
    isOpen: false,
    title: '',
    message: '',
    variant: 'warning',
    confirmText: 'Confirmar',
    onConfirm: () => {},
  });

  const handleScan = useCallback(async () => {
    if (!mp3Path) {
      setFeedback({ type: 'error', text: 'Selecione primeiro a pasta oficial de músicas (MP3).' });
      return;
    }
    setLoading(true);
    setFeedback(null);
    setSelectedPaths(new Set());
    try {
      const raw = await tauriInvoke<string>('scan_reference_map', {
        mp3Path,
        seratoPath: seratoPath || '',
      });
      const parsed = JSON.parse(raw);
      if (parsed.status === 'error') {
        throw new Error(parsed.message || 'Erro ao escanear ligações.');
      }
      setSummary(parsed.summary);
      setItems(parsed.items || []);
      setRootFolders(parsed.root_folders || []);
      setCrates(parsed.crates || []);
      setVisibleLimit(150);
      if ((parsed.summary?.outside_official_count || 0) === 0 && (parsed.summary?.missing_count || 0) === 0) {
        setStatusFilter('all');
      }
      onAddLog?.(
        `Mapa de Ligações: ${parsed.summary?.total_refs ?? 0} referências lidas (${parsed.summary?.outside_official_count ?? 0} fora da pasta oficial, ${parsed.summary?.missing_count ?? 0} ausentes).`,
        'info'
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setFeedback({ type: 'error', text: msg });
      onAddLog?.(`Erro no Mapa de Ligações: ${msg}`, 'error');
    } finally {
      setLoading(false);
    }
  }, [mp3Path, seratoPath, onAddLog]);

  const handleProposeRelinks = async () => {
    if (!mp3Path || items.length === 0) return;
    setProposing(true);
    setFeedback(null);
    try {
      const targets =
        selectedPaths.size > 0
          ? Array.from(selectedPaths)
          : items.filter((i) => i.status !== 'official').map((i) => i.rel_path);

      const raw = await tauriInvoke<string>('propose_reference_relinks', {
        mp3Path,
        seratoPath: seratoPath || '',
        targetsJson: JSON.stringify(targets),
      });
      const parsed = JSON.parse(raw);
      const proposalMap = new Map<string, { proposed_path: string; confidence: number; reason: string }>();
      for (const p of parsed.proposals || []) {
        proposalMap.set(p.rel_path, {
          proposed_path: p.proposed_path,
          confidence: p.confidence,
          reason: p.reason,
        });
      }

      setItems((prev) =>
        prev.map((it) => {
          const prop = proposalMap.get(it.rel_path);
          return prop ? { ...it, ...prop } : it;
        })
      );

      setFeedback({
        type: 'info',
        text: `Reavaliação concluída: ${parsed.matched ?? 0} novo(s) caminho(s) proposto(s) de ${parsed.total_evaluated ?? 0} analisado(s).`,
      });
      onAddLog?.(
        `Mapa de Ligações: ${parsed.matched ?? 0} propostas geradas na pasta oficial.`,
        'success'
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setFeedback({ type: 'error', text: msg });
    } finally {
      setProposing(false);
    }
  };

  const handlePreviewPrefix = async () => {
    if (!oldPrefix.trim() || !newPrefix.trim()) {
      setFeedback({ type: 'error', text: 'Informe o prefixo antigo e o novo prefixo.' });
      return;
    }
    setProposing(true);
    try {
      const raw = await tauriInvoke<string>('preview_reference_prefix_remap', {
        mp3Path,
        seratoPath: seratoPath || '',
        oldPrefix: oldPrefix.trim(),
        newPrefix: newPrefix.trim(),
      });
      const parsed: PrefixPreviewResult = JSON.parse(raw);
      setPrefixPreview(parsed);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setFeedback({ type: 'error', text: msg });
    } finally {
      setProposing(false);
    }
  };

  const executeApplyRelinks = async (relinkList: { rel_path: string; source_path: string }[]) => {
    setApplying(true);
    setFeedback(null);
    try {
      const raw = await tauriInvoke<string>('apply_reference_relinks', {
        mp3Path,
        seratoPath: seratoPath || '',
        itemsJson: JSON.stringify(relinkList),
      });
      const parsed = JSON.parse(raw);
      if (parsed.status === 'error') {
        throw new Error(parsed.message || 'Erro ao aplicar novos caminhos.');
      }
      setFeedback({
        type: 'success',
        text: parsed.message || `${relinkList.length} ligação(ões) atualizada(s) com sucesso.`,
      });
      onAddLog?.(parsed.message || 'Relinks aplicados no Mapa de Ligações.', 'success');
      await handleScan();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setFeedback({ type: 'error', text: msg });
      onAddLog?.(`Erro ao aplicar novos caminhos: ${msg}`, 'error');
    } finally {
      setApplying(false);
    }
  };

  const executeRemoveLinks = async (
    targetItems: { rel_path: string; crates?: string[] }[],
    scope: 'crates_only' | 'crates_and_db'
  ) => {
    setApplying(true);
    setFeedback(null);
    try {
      const raw = await tauriInvoke<string>('remove_reference_links', {
        mp3Path,
        seratoPath: seratoPath || '',
        itemsJson: JSON.stringify(targetItems),
        scope,
      });
      const parsed = JSON.parse(raw);
      if (parsed.status === 'error') {
        throw new Error(parsed.message || 'Erro ao remover ligações.');
      }
      setFeedback({
        type: 'success',
        text: parsed.message || 'Ligações removidas com segurança.',
      });
      onAddLog?.(parsed.message || 'Ligações removidas das crates.', 'success');
      await handleScan();
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      setFeedback({ type: 'error', text: msg });
      onAddLog?.(`Erro ao remover ligações: ${msg}`, 'error');
    } finally {
      setApplying(false);
    }
  };

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return items.filter((it) => {
      if (statusFilter === 'outside_official' && it.status !== 'outside_official') return false;
      if (statusFilter === 'external_volume' && !it.is_external_volume) return false;
      if (statusFilter === 'backup_pattern' && !it.is_backup_pattern) return false;
      if (statusFilter === 'missing' && it.status !== 'missing') return false;
      if (statusFilter === 'with_proposal' && !it.proposed_path) return false;
      if (statusFilter === 'official' && it.status !== 'official') return false;

      if (rootFilter !== 'ALL' && it.root_folder !== rootFilter) return false;

      if (crateFilter === '__NONE__') {
        if (it.crates.length > 0) return false;
      } else if (crateFilter !== 'ALL') {
        if (!it.crates.includes(crateFilter)) return false;
      }

      if (q) {
        const hay = `${it.filename} ${it.abs_path} ${it.crates.join(' ')} ${it.proposed_path || ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [items, statusFilter, rootFilter, crateFilter, searchQuery]);

  const visibleItems = useMemo(() => filteredItems.slice(0, visibleLimit), [filteredItems, visibleLimit]);

  const proposedCount = useMemo(() => items.filter((i) => Boolean(i.proposed_path)).length, [items]);

  const selectedItemsList = useMemo(
    () => items.filter((i) => selectedPaths.has(i.rel_path)),
    [items, selectedPaths]
  );

  const selectedWithProposal = useMemo(
    () => selectedItemsList.filter((i) => Boolean(i.proposed_path)),
    [selectedItemsList]
  );

  const toggleSelectAllVisible = () => {
    const allSelected = visibleItems.length > 0 && visibleItems.every((i) => selectedPaths.has(i.rel_path));
    setSelectedPaths((prev) => {
      const next = new Set(prev);
      if (allSelected) {
        visibleItems.forEach((i) => next.delete(i.rel_path));
      } else {
        visibleItems.forEach((i) => next.add(i.rel_path));
      }
      return next;
    });
  };

  const toggleItem = (relPath: string) => {
    setSelectedPaths((prev) => {
      const next = new Set(prev);
      if (next.has(relPath)) next.delete(relPath);
      else next.add(relPath);
      return next;
    });
  };

  const promptApplySelectedRelinks = () => {
    if (selectedWithProposal.length === 0) return;
    setConfirmState({
      isOpen: true,
      title: 'Aplicar novos caminhos no Serato',
      message: `Atualizar ${selectedWithProposal.length} ligação(ões) nas crates e no database V2 para os caminhos propostos?`,
      detail: 'Os arquivos de áudio locais não serão movidos nem apagados. Um backup automático das crates/database V2 será feito antes da gravação.',
      variant: 'info',
      confirmText: 'Aplicar Novos Caminhos',
      onConfirm: () => {
        setConfirmState((s) => ({ ...s, isOpen: false }));
        executeApplyRelinks(
          selectedWithProposal.map((i) => ({
            rel_path: i.rel_path,
            source_path: i.proposed_path!,
          }))
        );
      },
    });
  };

  const promptRemoveSelected = (scope: 'crates_only' | 'crates_and_db') => {
    if (selectedItemsList.length === 0) return;
    const isCratesOnly = scope === 'crates_only';
    setConfirmState({
      isOpen: true,
      title: isCratesOnly ? 'Remover ligações somente das Crates' : 'Remover ligações das Crates + database V2',
      message: `Remover ${selectedItemsList.length} referência(s) ${
        isCratesOnly ? 'apenas dos arquivos .crate' : 'das crates e do database V2 do Serato'
      }?`,
      detail: 'GARANTIA: Nenhum arquivo MP3/áudio local será apagado ou modificado no disco.',
      variant: 'danger',
      confirmText: isCratesOnly ? 'Remover das Crates' : 'Remover das Crates + DB',
      onConfirm: () => {
        setConfirmState((s) => ({ ...s, isOpen: false }));
        executeRemoveLinks(
          selectedItemsList.map((i) => ({ rel_path: i.rel_path })),
          scope
        );
      },
    });
  };

  return (
    <div className="flex flex-col gap-4 pb-6">
      {/* Cabeçalho de ações principais */}
      <div className="bg-serato-card border border-serato-border rounded-xl p-4 flex flex-wrap items-center justify-between gap-3">
        <div>
          <h3 className="text-sm font-semibold text-white flex items-center gap-2">
            <FolderGit2 className="w-4 h-4 text-cyan-400" />
            Mapa de Ligações da Biblioteca Serato
          </h3>
          <p className="text-xs text-serato-muted mt-0.5">
            Inspecione para onde cada música das suas crates e do <code className="text-gray-300">database V2</code> está apontando, proponha novos caminhos na pasta oficial ou remova ligações sem tocar nos arquivos locais.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleScan}
            disabled={loading || applying}
            className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-cyan-500 hover:bg-cyan-400 text-black flex items-center gap-1.5 transition disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
            {loading ? 'Lendo Serato...' : 'Escanear Ligações'}
          </button>

          <button
            onClick={handleProposeRelinks}
            disabled={proposing || applying || items.length === 0}
            className="px-3.5 py-2 rounded-lg text-xs font-semibold bg-purple-600/90 hover:bg-purple-500 text-white flex items-center gap-1.5 transition disabled:opacity-50"
          >
            <Wand2 className={`w-3.5 h-3.5 ${proposing ? 'animate-pulse' : ''}`} />
            {proposing
              ? 'Reavaliando...'
              : selectedPaths.size > 0
              ? `Propor Caminhos (${selectedPaths.size})`
              : 'Reavaliar & Propor Caminhos'}
          </button>

          <button
            onClick={() => setShowPrefixPanel((v) => !v)}
            disabled={items.length === 0}
            className="px-3 py-2 rounded-lg text-xs font-medium bg-white/5 hover:bg-white/10 border border-white/10 text-gray-200 flex items-center gap-1.5 transition disabled:opacity-50"
          >
            <FolderSearch className="w-3.5 h-3.5 text-amber-400" />
            Remapear Prefixo
          </button>
        </div>
      </div>

      {/* Feedback */}
      {feedback && (
        <div
          className={`px-4 py-2.5 rounded-lg border text-xs flex items-center justify-between ${
            feedback.type === 'error'
              ? 'bg-rose-500/10 border-rose-500/30 text-rose-300'
              : feedback.type === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
              : 'bg-cyan-500/10 border-cyan-500/30 text-cyan-200'
          }`}
        >
          <span>{feedback.text}</span>
          <button onClick={() => setFeedback(null)} className="text-xs opacity-70 hover:opacity-100 ml-3">
            Fechar
          </button>
        </div>
      )}

      {/* Cards de resumo */}
      {summary && (
        <div className="grid grid-cols-2 md:grid-cols-5 gap-2.5">
          <button
            onClick={() => setStatusFilter('all')}
            className={`text-left p-3 rounded-xl border transition ${
              statusFilter === 'all'
                ? 'bg-white/10 border-cyan-400/60'
                : 'bg-serato-card border-serato-border hover:border-white/20'
            }`}
          >
            <div className="text-[11px] text-serato-muted">Total de Ligações</div>
            <div className="text-lg font-bold text-white mt-0.5">{summary.total_refs.toLocaleString()}</div>
            <div className="text-[10px] text-serato-muted">{summary.crates_scanned} crates lidas</div>
          </button>

          <button
            onClick={() => setStatusFilter('official')}
            className={`text-left p-3 rounded-xl border transition ${
              statusFilter === 'official'
                ? 'bg-emerald-500/15 border-emerald-400/60'
                : 'bg-serato-card border-serato-border hover:border-white/20'
            }`}
          >
            <div className="text-[11px] text-emerald-300 flex items-center gap-1">
              <CheckCircle2 className="w-3 h-3" /> Na Pasta Oficial
            </div>
            <div className="text-lg font-bold text-emerald-400 mt-0.5">{summary.official_count.toLocaleString()}</div>
            <div className="text-[10px] text-serato-muted truncate">{mp3Path}</div>
          </button>

          <button
            onClick={() => setStatusFilter('outside_official')}
            className={`text-left p-3 rounded-xl border transition ${
              statusFilter === 'outside_official'
                ? 'bg-amber-500/15 border-amber-400/60'
                : 'bg-serato-card border-serato-border hover:border-white/20'
            }`}
          >
            <div className="text-[11px] text-amber-300 flex items-center gap-1">
              <HardDrive className="w-3 h-3" /> Fora da Pasta Oficial
            </div>
            <div className="text-lg font-bold text-amber-400 mt-0.5">
              {summary.outside_official_count.toLocaleString()}
            </div>
            <div className="text-[10px] text-serato-muted">
              {summary.backup_pattern_count} em pastas backup/duplicate
            </div>
          </button>

          <button
            onClick={() => setStatusFilter('missing')}
            className={`text-left p-3 rounded-xl border transition ${
              statusFilter === 'missing'
                ? 'bg-rose-500/15 border-rose-400/60'
                : 'bg-serato-card border-serato-border hover:border-white/20'
            }`}
          >
            <div className="text-[11px] text-rose-300 flex items-center gap-1">
              <AlertTriangle className="w-3 h-3" /> Ausentes (?)
            </div>
            <div className="text-lg font-bold text-rose-400 mt-0.5">{summary.missing_count.toLocaleString()}</div>
            <div className="text-[10px] text-serato-muted">Não existem no caminho</div>
          </button>

          <button
            onClick={() => setStatusFilter('with_proposal')}
            className={`text-left p-3 rounded-xl border transition ${
              statusFilter === 'with_proposal'
                ? 'bg-purple-500/15 border-purple-400/60'
                : 'bg-serato-card border-serato-border hover:border-white/20'
            }`}
          >
            <div className="text-[11px] text-purple-300 flex items-center gap-1">
              <Sparkles className="w-3 h-3" /> Com Novo Caminho
            </div>
            <div className="text-lg font-bold text-purple-400 mt-0.5">{proposedCount.toLocaleString()}</div>
            <div className="text-[10px] text-serato-muted">Prontas para relink lógico</div>
          </button>
        </div>
      )}

      {/* Painel de remapeamento por prefixo */}
      {showPrefixPanel && (
        <div className="bg-serato-card border border-amber-500/30 rounded-xl p-4 flex flex-col gap-3">
          <div className="flex items-center justify-between">
            <h4 className="text-xs font-semibold text-amber-300 flex items-center gap-1.5">
              <FolderSearch className="w-4 h-4" />
              Redirecionar Prefixo de Pasta em Lote (Localizar & Substituir no Serato)
            </h4>
            <button onClick={() => setShowPrefixPanel(false)} className="text-xs text-serato-muted hover:text-white">
              Fechar
            </button>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            <div>
              <label className="text-[11px] text-serato-muted block mb-1">Prefixo Atual (origem indesejada)</label>
              <input
                type="text"
                value={oldPrefix}
                onChange={(e) => setOldPrefix(e.target.value)}
                placeholder="/Volumes/Dados/BKP Musicas MacAir duplicadas"
                className="w-full px-3 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs text-white focus:outline-none focus:border-amber-400"
              />
            </div>
            <div>
              <label className="text-[11px] text-serato-muted block mb-1">Novo Prefixo (pasta oficial)</label>
              <input
                type="text"
                value={newPrefix}
                onChange={(e) => setNewPrefix(e.target.value)}
                placeholder={mp3Path}
                className="w-full px-3 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs text-white focus:outline-none focus:border-cyan-400"
              />
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={handlePreviewPrefix}
              disabled={proposing}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-500 hover:bg-amber-400 text-black transition"
            >
              Simular Remapeamento
            </button>
            {prefixPreview && (
              <span className="text-xs text-gray-300">
                Encontradas <b>{prefixPreview.total_matched}</b> referências —{' '}
                <span className="text-emerald-400">{prefixPreview.found_count} existem no destino</span>,{' '}
                <span className="text-rose-400">{prefixPreview.missing_at_target_count} não encontradas</span>.
              </span>
            )}
            {prefixPreview && prefixPreview.found_count > 0 && (
              <button
                onClick={() => {
                  const valid = prefixPreview.items
                    .filter((i) => i.exists_at_target)
                    .map((i) => ({ rel_path: i.rel_path, source_path: i.proposed_path }));
                  setConfirmState({
                    isOpen: true,
                    title: 'Aplicar Remapeamento por Prefixo',
                    message: `Atualizar ${valid.length} ligação(ões) encontradas no novo prefixo?`,
                    detail: 'Somente as referências em .crate e database V2 serão alteradas. Nenhum arquivo local será movido.',
                    variant: 'info',
                    confirmText: 'Aplicar Remapeamento',
                    onConfirm: () => {
                      setConfirmState((s) => ({ ...s, isOpen: false }));
                      executeApplyRelinks(valid);
                    },
                  });
                }}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500 hover:bg-emerald-400 text-black transition"
              >
                Aplicar nos {prefixPreview.found_count} válidos
              </button>
            )}
          </div>
        </div>
      )}

      {/* Barra de filtros */}
      {items.length > 0 && (
        <div className="bg-serato-card border border-serato-border rounded-xl p-3 flex flex-wrap items-center gap-2.5">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="w-3.5 h-3.5 text-serato-muted absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Buscar por música, caminho ou crate..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs text-white focus:outline-none focus:border-cyan-400"
            />
          </div>

          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as StatusFilter)}
            className="px-2.5 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs text-gray-200 focus:outline-none"
          >
            <option value="all">Status: Todos</option>
            <option value="outside_official">Fora da Pasta Oficial</option>
            <option value="external_volume">Em Volumes Externos (/Volumes/...)</option>
            <option value="backup_pattern">Pastas de Backup / Duplicate</option>
            <option value="missing">Ausentes (?)</option>
            <option value="with_proposal">Com Novo Caminho Proposto</option>
            <option value="official">Na Pasta Oficial</option>
          </select>

          <select
            value={rootFilter}
            onChange={(e) => setRootFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs text-gray-200 max-w-[260px] focus:outline-none"
          >
            <option value="ALL">Pasta Raiz: Todas ({rootFolders.length})</option>
            {rootFolders.map((rf) => (
              <option key={rf.root_folder} value={rf.root_folder}>
                {rf.root_folder} ({rf.total})
              </option>
            ))}
          </select>

          <select
            value={crateFilter}
            onChange={(e) => setCrateFilter(e.target.value)}
            className="px-2.5 py-1.5 rounded-lg bg-black/40 border border-white/10 text-xs text-gray-200 max-w-[200px] focus:outline-none"
          >
            <option value="ALL">Crate: Todas</option>
            <option value="__NONE__">Sem Crate (só database V2)</option>
            {crates.map((c) => (
              <option key={c.name} value={c.name}>
                {c.name.replace(/%%/g, ' / ')} ({c.count})
              </option>
            ))}
          </select>
        </div>
      )}

      {/* Barra de ações em lote */}
      {selectedPaths.size > 0 && (
        <div className="bg-cyan-950/40 border border-cyan-500/40 rounded-xl px-4 py-2.5 flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs text-cyan-200 font-medium">
            <b>{selectedPaths.size}</b> ligação(ões) selecionada(s)
            {selectedWithProposal.length > 0 && (
              <span className="text-purple-300 ml-2">({selectedWithProposal.length} com caminho proposto)</span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {selectedWithProposal.length > 0 && (
              <button
                onClick={promptApplySelectedRelinks}
                disabled={applying}
                className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-emerald-500 hover:bg-emerald-400 text-black flex items-center gap-1.5 transition"
              >
                <Link2 className="w-3.5 h-3.5" />
                Aplicar Novos Caminhos ({selectedWithProposal.length})
              </button>
            )}
            <button
              onClick={() => promptRemoveSelected('crates_only')}
              disabled={applying}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-amber-500/90 hover:bg-amber-400 text-black flex items-center gap-1.5 transition"
            >
              <Unlink className="w-3.5 h-3.5" />
              Remover Somente das Crates
            </button>
            <button
              onClick={() => promptRemoveSelected('crates_and_db')}
              disabled={applying}
              className="px-3 py-1.5 rounded-lg text-xs font-semibold bg-rose-600 hover:bg-rose-500 text-white flex items-center gap-1.5 transition"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Remover das Crates + database V2
            </button>
          </div>
        </div>
      )}

      {/* Tabela de ligações */}
      {items.length === 0 && !loading ? (
        <div className="bg-serato-card border border-serato-border rounded-xl p-10 text-center">
          <FolderGit2 className="w-10 h-10 text-cyan-400/50 mx-auto mb-3" />
          <p className="text-sm font-medium text-white">Nenhuma leitura realizada ainda</p>
          <p className="text-xs text-serato-muted mt-1 max-w-md mx-auto">
            Clique em <b>Escanear Ligações</b> para listar todos os caminhos gravados nas suas crates e no{' '}
            <code className="text-gray-300">database V2</code> e identificar faixas apontando para pastas erradas ou backups.
          </p>
        </div>
      ) : (
        <div className="bg-serato-card border border-serato-border rounded-xl overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-white/10 bg-black/30 text-[11px] text-serato-muted uppercase tracking-wider">
                  <th className="p-3 w-9">
                    <input
                      type="checkbox"
                      checked={visibleItems.length > 0 && visibleItems.every((i) => selectedPaths.has(i.rel_path))}
                      onChange={toggleSelectAllVisible}
                      className="rounded border-white/20 bg-black/40"
                    />
                  </th>
                  <th className="p-3">Arquivo & Crates</th>
                  <th className="p-3">Caminho Atual (Location)</th>
                  <th className="p-3">Novo Caminho Proposto</th>
                  <th className="p-3 text-right">Ações</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/5 text-xs">
                {visibleItems.map((it) => {
                  const checked = selectedPaths.has(it.rel_path);
                  return (
                    <tr key={it.rel_path} className={`hover:bg-white/[0.03] ${checked ? 'bg-cyan-500/5' : ''}`}>
                      <td className="p-3 align-top">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleItem(it.rel_path)}
                          className="rounded border-white/20 bg-black/40 mt-0.5"
                        />
                      </td>
                      <td className="p-3 align-top max-w-[260px]">
                        <div className="font-medium text-white truncate" title={it.filename}>
                          {it.filename}
                        </div>
                        <div className="flex flex-wrap items-center gap-1 mt-1">
                          {it.status === 'official' && (
                            <span className="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-300 text-[10px]">
                              Oficial
                            </span>
                          )}
                          {it.status === 'outside_official' && (
                            <span className="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 text-[10px]">
                              Fora da Pasta
                            </span>
                          )}
                          {it.status === 'missing' && (
                            <span className="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 text-[10px]">
                              Ausente (?)
                            </span>
                          )}
                          {it.is_backup_pattern && (
                            <span className="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 text-[10px]">
                              Backup/Dup
                            </span>
                          )}
                          {it.crates.length > 0 ? (
                            <span
                              className="px-1.5 py-0.5 rounded bg-white/10 text-gray-300 text-[10px]"
                              title={it.crates.map((c) => c.replace(/%%/g, ' / ')).join('\n')}
                            >
                              {it.crates.length} crate{it.crates.length > 1 ? 's' : ''}
                            </span>
                          ) : (
                            <span className="px-1.5 py-0.5 rounded bg-white/5 text-serato-muted text-[10px]">
                              Só DB V2
                            </span>
                          )}
                          {it.exists && (
                            <span className="text-[10px] text-serato-muted">{formatBytes(it.size_bytes)}</span>
                          )}
                        </div>
                      </td>
                      <td className="p-3 align-top max-w-[340px]">
                        <div
                          className={`font-mono text-[11px] break-all ${
                            it.status === 'official'
                              ? 'text-gray-300'
                              : it.status === 'missing'
                              ? 'text-rose-300'
                              : 'text-amber-300'
                          }`}
                        >
                          {it.abs_path}
                        </div>
                      </td>
                      <td className="p-3 align-top max-w-[320px]">
                        {it.proposed_path ? (
                          <div>
                            <div className="font-mono text-[11px] text-emerald-300 break-all">{it.proposed_path}</div>
                            <div className="text-[10px] text-purple-300 mt-0.5">
                              {it.confidence}% • {it.reason}
                            </div>
                          </div>
                        ) : (
                          <span className="text-[11px] text-serato-muted">—</span>
                        )}
                      </td>
                      <td className="p-3 align-top text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1">
                          {it.exists && onPlayTrack && (
                            <button
                              onClick={() => onPlayTrack({ caminho: it.abs_path, nome: it.filename })}
                              title="Ouvir faixa"
                              className="p-1.5 rounded-lg hover:bg-white/10 text-gray-300 hover:text-white"
                            >
                              <Play className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {it.exists && onOpenFileInFinder && (
                            <button
                              onClick={() => onOpenFileInFinder(it.abs_path)}
                              title="Revelar no Finder"
                              className="p-1.5 rounded-lg hover:bg-white/10 text-gray-300 hover:text-white"
                            >
                              <ExternalLink className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {it.proposed_path && (
                            <button
                              onClick={() =>
                                executeApplyRelinks([{ rel_path: it.rel_path, source_path: it.proposed_path! }])
                              }
                              disabled={applying}
                              title="Aplicar novo caminho proposto"
                              className="p-1.5 rounded-lg bg-emerald-500/20 hover:bg-emerald-500/30 text-emerald-300"
                            >
                              <Link2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                          {it.crates.length > 0 && (
                            <button
                              onClick={() =>
                                setConfirmState({
                                  isOpen: true,
                                  title: 'Remover ligação somente das Crates',
                                  message: `Remover "${it.filename}" das ${it.crates.length} crate(s)?`,
                                  detail: 'O arquivo de áudio local NÃO será apagado.',
                                  variant: 'warning',
                                  confirmText: 'Remover da Crate',
                                  onConfirm: () => {
                                    setConfirmState((s) => ({ ...s, isOpen: false }));
                                    executeRemoveLinks([{ rel_path: it.rel_path }], 'crates_only');
                                  },
                                })
                              }
                              disabled={applying}
                              title="Remover ligação somente das crates (não apaga arquivo local)"
                              className="p-1.5 rounded-lg hover:bg-rose-500/20 text-rose-300"
                            >
                              <Unlink className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {filteredItems.length > visibleLimit && (
            <div className="p-3 border-t border-white/10 flex items-center justify-between text-xs text-serato-muted">
              <span>
                Mostrando {visibleItems.length} de {filteredItems.length} ligações filtradas
              </span>
              <button
                onClick={() => setVisibleLimit((v) => v + 200)}
                className="px-3 py-1 rounded-lg bg-white/10 hover:bg-white/15 text-white font-medium"
              >
                Carregar mais 200
              </button>
            </div>
          )}
        </div>
      )}

      <ConfirmModal
        isOpen={confirmState.isOpen}
        title={confirmState.title}
        message={confirmState.message}
        detail={confirmState.detail}
        variant={confirmState.variant}
        confirmText={confirmState.confirmText}
        onConfirm={confirmState.onConfirm}
        onCancel={() => setConfirmState((s) => ({ ...s, isOpen: false }))}
      />
    </div>
  );
};

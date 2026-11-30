import React from 'react';
import { Zap, Loader2, FileSpreadsheet, Search, Download, ArrowRight } from 'lucide-react';
import { SyncSummary } from '../types';

interface SyncControlsProps {
  isRunning: boolean;
  onStartSync: (dryRun: boolean) => void;
  canStart: boolean;
  hasApprovedPlan?: boolean;
  exportCsv: boolean;
  setExportCsv: (val: boolean) => void;
  summary: SyncSummary | null;
  seratoRunning?: boolean;
  onExportReport?: () => void;
}

export const SyncControls: React.FC<SyncControlsProps> = ({
  isRunning,
  onStartSync,
  canStart,
  hasApprovedPlan = false,
  exportCsv,
  setExportCsv,
  summary,
  seratoRunning = false,
  onExportReport
}) => {
  return (
    <div className="bg-serato-card/80 border border-serato-cardBorder rounded-xl px-4 py-3 shadow-lg flex flex-col lg:flex-row lg:items-center justify-between gap-3 shrink-0">
      {/* Resumo Numérico Limpo (Somente Leitura — sem aparência de botões) */}
      <div className="flex flex-wrap items-center gap-4 md:gap-6 text-xs">
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">Músicas Mapeadas</div>
          <div className="text-base font-bold text-white font-mono">
            {summary ? summary.total_faixas.toLocaleString() : '—'}
          </div>
        </div>
        <div className="h-7 w-px bg-slate-800 hidden sm:block" />
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">
            {summary?.dry_run ? 'A Atualizar' : 'Atualizadas'}
          </div>
          <div className="text-base font-bold text-emerald-400 font-mono">
            {summary ? summary.crates_gravadas : '—'}
          </div>
        </div>
        <div className="h-7 w-px bg-slate-800 hidden sm:block" />
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">Sem Alteração</div>
          <div className="text-base font-bold text-slate-300 font-mono">
            {summary ? summary.crates_inalteradas : '—'}
          </div>
        </div>
        <div className="h-7 w-px bg-slate-800 hidden sm:block" />
        <div>
          <div className="text-[10px] uppercase tracking-wider text-slate-400 font-semibold">Duplicadas</div>
          <div className={`text-base font-bold font-mono ${(summary?.total_duplicados || 0) > 0 ? 'text-amber-400' : 'text-slate-400'}`}>
            {summary ? summary.total_duplicados : '—'}
          </div>
        </div>
      </div>

      {/* Fluxo Guiado: Passo 1 -> Passo 2 + Opções Secundárias */}
      <div className="flex flex-wrap items-center gap-2.5 justify-end">
        <div className="flex items-center gap-3 mr-2 text-xs text-slate-400">
          <label className="flex items-center gap-1.5 cursor-pointer select-none hover:text-slate-200 transition">
            <input
              type="checkbox"
              checked={exportCsv}
              onChange={(e) => setExportCsv(e.target.checked)}
              disabled={isRunning}
              className="rounded bg-serato-dark border-slate-700 text-serato-cyan focus:ring-0 cursor-pointer"
            />
            <FileSpreadsheet className="w-3.5 h-3.5 text-slate-400" />
            <span>CSV</span>
          </label>

          {summary && onExportReport && (
            <button
              type="button"
              onClick={onExportReport}
              disabled={isRunning}
              className="text-slate-300 hover:text-white underline underline-offset-2 flex items-center gap-1 cursor-pointer disabled:opacity-40"
              title="Exportar diagnóstico consolidado em JSON"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Exportar JSON</span>
            </button>
          )}
        </div>

        {/* Passo 1: Analisar */}
        <button
          type="button"
          onClick={() => onStartSync(true)}
          disabled={!canStart || isRunning}
          className={`px-4 py-2 rounded-lg font-bold text-xs transition-all flex items-center justify-center gap-1.5 cursor-pointer ${
            isRunning || !canStart
              ? 'bg-slate-800 text-slate-500 cursor-not-allowed'
              : hasApprovedPlan
              ? 'bg-slate-800 hover:bg-slate-700 text-serato-cyan border border-serato-cyan/40'
              : 'bg-serato-cyan hover:bg-cyan-300 text-slate-950 shadow-md shadow-cyan-500/20'
          }`}
          title="Passo 1: Verifica novidades e alterações sem modificar nada no disco"
        >
          {isRunning && !hasApprovedPlan ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Search className="w-3.5 h-3.5" />
          )}
          <span>1. Analisar Biblioteca</span>
        </button>

        <ArrowRight className="w-3.5 h-3.5 text-slate-600 hidden sm:block" />

        {/* Passo 2: Aplicar */}
        <button
          type="button"
          onClick={() => onStartSync(false)}
          disabled={!canStart || isRunning || !hasApprovedPlan}
          className={`px-4 py-2 rounded-lg font-bold text-xs transition-all flex items-center justify-center gap-1.5 cursor-pointer ${
            isRunning
              ? 'bg-slate-800 text-slate-400 cursor-not-allowed'
              : !canStart || !hasApprovedPlan
              ? 'bg-slate-900 text-slate-500 border border-slate-800 cursor-not-allowed'
              : seratoRunning
              ? 'bg-amber-500/20 text-amber-300 border border-amber-500/60 hover:bg-amber-500/30'
              : 'bg-emerald-500 hover:bg-emerald-400 text-slate-950 shadow-md shadow-emerald-500/25'
          }`}
          title={
            seratoRunning
              ? 'Feche o Serato DJ Pro para liberar a gravação no disco'
              : !hasApprovedPlan
              ? 'Execute o Passo 1 (Analisar Biblioteca) antes de aplicar'
              : 'Passo 2: Gravar alterações aprovadas nas crates do Serato'
          }
        >
          {isRunning ? (
            <>
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
              <span>Processando...</span>
            </>
          ) : seratoRunning ? (
            <>
              <Zap className="w-3.5 h-3.5" />
              <span>2. Feche o Serato para Aplicar</span>
            </>
          ) : !hasApprovedPlan ? (
            <>
              <Zap className="w-3.5 h-3.5" />
              <span>2. Aplicar (Analise primeiro)</span>
            </>
          ) : (
            <>
              <Zap className="w-3.5 h-3.5 fill-current" />
              <span>2. Aplicar Alterações</span>
            </>
          )}
        </button>
      </div>
    </div>
  );
};

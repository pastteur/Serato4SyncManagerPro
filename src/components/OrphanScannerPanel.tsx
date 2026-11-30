import React, { useState } from 'react';
import { HardDrive, FolderSearch } from 'lucide-react';
import { OrphanFilesModal, OrphanReportData } from './OrphanFilesModal';
import { PlayingTrackInfo } from './AudioPlayerBar';

interface OrphanScannerPanelProps {
  mp3Path: string;
  seratoPath: string;
  onAddLog: (msg: string) => void;
  onOpenFileInFinder?: (path: string) => void;
  onMoveToTrash?: (filePath: string, itemId: string) => Promise<boolean>;
  onPlayTrack?: (track: PlayingTrackInfo) => void;
}

const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);

export const OrphanScannerPanel: React.FC<OrphanScannerPanelProps> = ({
  mp3Path,
  seratoPath,
  onAddLog,
  onOpenFileInFinder,
  onMoveToTrash,
  onPlayTrack,
}) => {
  const [isScanningOrphans, setIsScanningOrphans] = useState(false);
  const [orphanReport, setOrphanReport] = useState<OrphanReportData | null>(null);
  const [isOrphanModalOpen, setIsOrphanModalOpen] = useState(false);

  const handleScanOrphans = async () => {
    if (!isTauri || !mp3Path || !seratoPath) {
      alert('Selecione as pastas MP3 Master e _Serato_ para varrer órfãos.');
      return;
    }
    setIsScanningOrphans(true);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const resJson = await invoke<string>('scan_unused_files', { mp3Path, seratoPath });
      const data = JSON.parse(resJson);
      setOrphanReport(data);
      onAddLog(`🔍 Varredura de Órfãos: ${data.total_unused || 0} faixas encontradas (${data.total_unused_gb || 0} GB sem Crate).`);
    } catch (e: any) {
      alert(`Erro ao escanear órfãos: ${e}`);
    } finally {
      setIsScanningOrphans(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="bg-serato-card border border-serato-cardBorder rounded-2xl p-5 shadow-lg space-y-3">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 bg-amber-500/10 border border-amber-500/30 rounded-xl text-amber-400">
              <HardDrive className="w-5 h-5" />
            </div>
            <div>
              <h4 className="text-sm font-bold text-white">Scanner de Arquivos Órfãos</h4>
              <p className="text-xs text-slate-400">Encontra áudios no SSD fora de qualquer Crate do Serato.</p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleScanOrphans}
            disabled={isScanningOrphans || !mp3Path || !seratoPath}
            className="px-3.5 py-2 rounded-xl text-xs font-bold bg-amber-500/10 hover:bg-amber-500/20 text-amber-300 border border-amber-500/30 transition disabled:opacity-50 cursor-pointer"
          >
            {isScanningOrphans ? 'Varrendo...' : 'Escanear Órfãos'}
          </button>
        </div>

        {orphanReport && (
          <div className="p-3.5 bg-slate-900/60 border border-slate-800 rounded-xl text-xs space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-slate-300">Faixas Órfãs Encontradas:</span>
              <span className="font-bold text-amber-400 font-mono">{orphanReport.total_unused} faixas</span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-300">Espaço Ocupado sem Crate:</span>
              <span className="font-bold text-rose-400 font-mono">{orphanReport.total_unused_gb} GB</span>
            </div>
            <p className="text-[11px] text-slate-500">
              Essas faixas estão no HD mas não foram adicionadas a nenhuma playlist do Serato.
            </p>
            <div className="pt-2">
              <button
                type="button"
                onClick={() => setIsOrphanModalOpen(true)}
                className="w-full flex items-center justify-center gap-2 px-3 py-2 rounded-xl text-xs font-bold bg-amber-400 hover:bg-amber-300 text-black transition cursor-pointer shadow-sm"
              >
                <FolderSearch className="w-4 h-4" />
                <span>Visualizar, Reproduzir &amp; Tratar Órfãos</span>
              </button>
            </div>
          </div>
        )}
      </div>

      <OrphanFilesModal
        isOpen={isOrphanModalOpen}
        onClose={() => setIsOrphanModalOpen(false)}
        report={orphanReport}
        mp3Path={mp3Path}
        seratoPath={seratoPath}
        onOpenFileInFinder={onOpenFileInFinder}
        onPlayTrack={(track) => {
          if (onPlayTrack) {
            onPlayTrack({ caminho: track.caminho, nome: track.nome, artista: track.artista });
          }
        }}
        onMoveToTrash={onMoveToTrash}
        onAddLog={onAddLog}
        onUpdateReport={(updated) => setOrphanReport(updated)}
      />
    </div>
  );
};

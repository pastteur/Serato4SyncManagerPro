import React, { useState, useEffect, useRef } from 'react';
import {
  Radio, X, Minimize2, Maximize2, RefreshCw, Loader2, Copy, Check,
  Sparkles, KeyRound, Disc, ArrowRight
} from 'lucide-react';
import { PlayingTrackInfo } from './AudioPlayerBar';

interface FloatingRecognizerModalProps {
  isOpen: boolean;
  onClose: () => void;
  track: PlayingTrackInfo | null;
  onAddLog?: (msg: string) => void;
}

interface CandidateItem {
  fonte: string;
  confianca: number;
  artista: string;
  titulo: string;
  album: string;
  ano: string;
  capa: string;
  duracao_seg: number;
}

export const FloatingRecognizerModal: React.FC<FloatingRecognizerModalProps> = ({
  isOpen,
  onClose,
  track,
  onAddLog,
}) => {
  const isTauri = typeof window !== 'undefined' && ('__TAURI_INTERNALS__' in window || '__TAURI__' in window);
  const [minimized, setMinimized] = useState(false);
  const [loading, setLoading] = useState(false);
  const [autoRecognize, setAutoRecognize] = useState<boolean>(() => {
    try {
      return localStorage.getItem('serato_recognizer_auto') === '1';
    } catch {
      return false;
    }
  });
  const [acoustidKey, setAcoustidKey] = useState<string>(() => {
    try {
      return localStorage.getItem('serato_acoustid_key') || '';
    } catch {
      return '';
    }
  });
  const [showKeyConfig, setShowKeyConfig] = useState(false);
  const [audioOnly, setAudioOnly] = useState<boolean>(true);
  const [candidates, setCandidates] = useState<CandidateItem[]>([]);
  const [engineInfo, setEngineInfo] = useState<{ shazam?: boolean; fpcalc?: boolean; acoustid?: boolean } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const reqSeqRef = useRef<number>(0);

  // Posição arrastável (left/top naturais: mouse cima = janela sobe)
  const [pos, setPos] = useState<{ x: number; y: number }>(() => {
    const w = typeof window !== 'undefined' ? window.innerWidth : 1080;
    return { x: Math.max(16, w - 414), y: 76 };
  });
  const dragRef = useRef<{ dragging: boolean; startX: number; startY: number; origX: number; origY: number }>({
    dragging: false, startX: 0, startY: 0, origX: 24, origY: 76,
  });

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!dragRef.current.dragging) return;
      const dx = e.clientX - dragRef.current.startX;
      const dy = e.clientY - dragRef.current.startY;
      setPos({
        x: Math.max(8, Math.min(window.innerWidth - 200, dragRef.current.origX + dx)),
        y: Math.max(8, Math.min(window.innerHeight - 56, dragRef.current.origY + dy)),
      });
    };
    const stopDrag = () => {
      dragRef.current.dragging = false;
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', stopDrag);
    window.addEventListener('blur', stopDrag);
    return () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', stopDrag);
      window.removeEventListener('blur', stopDrag);
    };
  }, []);

  const startDrag = (e: React.MouseEvent) => {
    dragRef.current = {
      dragging: true,
      startX: e.clientX,
      startY: e.clientY,
      origX: pos.x,
      origY: pos.y,
    };
  };

  useEffect(() => {
    try {
      localStorage.setItem('serato_recognizer_auto', autoRecognize ? '1' : '0');
    } catch {
      /* ignore */
    }
  }, [autoRecognize]);

  useEffect(() => {
    try {
      localStorage.setItem('serato_acoustid_key', acoustidKey);
    } catch {
      /* ignore */
    }
  }, [acoustidKey]);

  const runRecognize = async (force = false, overrideAudioOnly?: boolean) => {
    if (!isTauri || !track?.caminho) return;
    const seq = ++reqSeqRef.current;
    const useAudioOnly = overrideAudioOnly !== undefined ? overrideAudioOnly : audioOnly;
    setLoading(true);
    setErrorMsg(null);
    setCandidates([]);
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const raw = await invoke<string>('recognize_audio_track', {
        filepath: track.caminho,
        acoustidKey,
        startSec: null,
        force,
        audioOnly: useAudioOnly,
      });
      if (seq !== reqSeqRef.current) return;
      const res = JSON.parse(raw);
      if (res.sucesso) {
        setCandidates(res.candidatos || []);
        setEngineInfo({
          shazam: Boolean(res.shazam_disponivel),
          fpcalc: Boolean(res.fpcalc_disponivel),
          acoustid: Boolean(res.acoustid_configurado),
        });
        if ((res.candidatos || []).length === 0) {
          setErrorMsg(
            useAudioOnly
              ? 'Não identificado apenas pelo áudio (pode ser remix/ao vivo/edit). Tente buscar também por Nome/Tag.'
              : 'Nenhuma correspondência encontrada nas fontes consultadas.'
          );
        }
      } else {
        setErrorMsg(res.erro || 'Falha ao identificar faixa.');
      }
    } catch (e) {
      if (seq !== reqSeqRef.current) return;
      const rawErr = String(e);
      try {
        const parsedErr = JSON.parse(rawErr);
        setErrorMsg(parsedErr.mensagem || parsedErr.erro || rawErr);
      } catch {
        setErrorMsg(rawErr);
      }
    } finally {
      if (seq === reqSeqRef.current) {
        setLoading(false);
      }
    }
  };

  useEffect(() => {
    if (isOpen && autoRecognize && track?.caminho) {
      runRecognize(false);
    } else if (!track) {
      setCandidates([]);
    }
  }, [track?.caminho, isOpen, autoRecognize]);

  if (!isOpen) return null;

  const copyCandidate = (c: CandidateItem) => {
    const text = `${c.artista} - ${c.titulo}`;
    navigator.clipboard?.writeText(text);
    setCopiedKey(text);
    setTimeout(() => setCopiedKey(k => (k === text ? null : k)), 1500);
  };

  const applyToBlocks = (c: CandidateItem) => {
    if (!track?.caminho) return;
    window.dispatchEvent(
      new CustomEvent('recognizer-apply-to-blocks', {
        detail: {
          caminho: track.caminho,
          artist: c.artista,
          title: c.titulo,
        },
      })
    );
    if (onAddLog) {
      onAddLog(`✨ Identificação aplicada nos bloquinhos: ${c.artista} - ${c.titulo}`);
    }
  };

  if (minimized) {
    const top = candidates[0];
    return (
      <div
        style={{ left: pos.x, top: pos.y }}
        className="fixed z-50 glass-panel border border-serato-cyan/50 rounded-full px-3.5 py-2 shadow-2xl flex items-center gap-2.5 bg-[#0a0f1c]/95 backdrop-blur-md"
      >
        <Radio className={`w-4 h-4 text-serato-cyan ${loading ? 'animate-pulse' : ''}`} />
        <span className="text-xs font-semibold text-white max-w-[220px] truncate">
          {loading ? 'Identificando...' : top ? `${top.artista} - ${top.titulo}` : track?.nome || 'Identificador'}
        </span>
        <button type="button" onClick={() => setMinimized(false)} className="p-1 text-slate-300 hover:text-white cursor-pointer" title="Expandir">
          <Maximize2 className="w-3.5 h-3.5" />
        </button>
        <button type="button" onClick={onClose} className="p-1 text-slate-400 hover:text-rose-400 cursor-pointer" title="Fechar">
          <X className="w-3.5 h-3.5" />
        </button>
      </div>
    );
  }

  return (
    <div
      style={{ left: pos.x, top: pos.y }}
      className="fixed z-50 w-[390px] max-w-[calc(100vw-24px)] rounded-2xl border border-serato-cyan/40 bg-[#0b101d]/95 backdrop-blur-xl shadow-2xl overflow-hidden flex flex-col"
    >
      {/* Barra de título arrastável */}
      <div
        onMouseDown={startDrag}
        className="px-3.5 py-2.5 bg-gradient-to-r from-cyan-950/80 to-slate-900 border-b border-white/10 flex items-center justify-between cursor-move select-none"
      >
        <div className="flex items-center gap-2">
          <Radio className={`w-4 h-4 text-serato-cyan ${loading ? 'animate-ping' : ''}`} />
          <span className="text-xs font-bold text-white tracking-wide">Identificador de Música (Shazam-Like)</span>
        </div>
        <div className="flex items-center gap-1" onMouseDown={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => setShowKeyConfig(v => !v)}
            className="p-1 rounded hover:bg-white/10 text-slate-300 cursor-pointer"
            title="Configurar chave AcoustID (Fingerprint)"
          >
            <KeyRound className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => setMinimized(true)}
            className="p-1 rounded hover:bg-white/10 text-slate-300 cursor-pointer"
            title="Minimizar"
          >
            <Minimize2 className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded hover:bg-white/10 text-slate-400 hover:text-rose-400 cursor-pointer"
            title="Fechar"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Configuração opcional de AcoustID Key */}
      {showKeyConfig && (
        <div className="px-3.5 py-2 bg-black/40 border-b border-white/10 space-y-1.5 text-[11px]">
          <div className="text-slate-300 font-semibold flex items-center justify-between">
            <span>Chave API AcoustID (para Fingerprint fpcalc)</span>
            <span className="text-[10px] text-slate-400">grátis em acoustid.org</span>
          </div>
          <input
            type="text"
            value={acoustidKey}
            onChange={(e) => setAcoustidKey(e.target.value)}
            placeholder="Cole sua Client API Key do AcoustID (opcional)"
            className="w-full px-2 py-1 rounded bg-serato-dark border border-white/15 text-xs text-white font-mono"
          />
        </div>
      )}

      {/* Faixa em reprodução + controles */}
      <div className="p-3.5 space-y-3">
        <div className="p-2.5 rounded-xl bg-black/35 border border-white/10">
          <div className="text-[10px] font-mono uppercase text-slate-400">Arquivo em Reprodução</div>
          <div className="text-xs font-bold text-white truncate mt-0.5" title={track?.nome || ''}>
            {track ? track.nome : 'Nenhuma faixa tocando no player'}
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-col gap-1">
            <label className="flex items-center gap-1.5 text-[11px] text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={autoRecognize}
                onChange={(e) => setAutoRecognize(e.target.checked)}
              />
              <span>Auto-identificar ao dar Play</span>
            </label>
            <label className="flex items-center gap-1.5 text-[11px] text-serato-cyan cursor-pointer" title="Desconsidera o nome/tag do arquivo e identifica apenas ouvindo o áudio (Shazam / AcoustID)">
              <input
                type="checkbox"
                checked={audioOnly}
                onChange={(e) => setAudioOnly(e.target.checked)}
              />
              <span>🎧 Somente Áudio (ignorar nome)</span>
            </label>
          </div>

          <button
            type="button"
            disabled={loading || !track?.caminho}
            onClick={() => runRecognize(true)}
            className="px-3 py-1.5 rounded-lg text-xs font-bold bg-serato-cyan text-black hover:brightness-110 disabled:opacity-40 flex items-center gap-1.5 cursor-pointer"
          >
            {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            <span>{loading ? 'Buscando...' : 'Identificar Agora'}</span>
          </button>
        </div>

        {errorMsg && (
          <div className="p-2 rounded-lg bg-rose-500/10 border border-rose-500/30 text-[11px] text-rose-300 space-y-1.5">
            <div>{errorMsg}</div>
            {audioOnly && track?.caminho && (
              <button
                type="button"
                onClick={() => runRecognize(true, false)}
                className="px-2 py-0.5 rounded bg-white/10 hover:bg-white/20 text-white text-[10px] font-semibold cursor-pointer"
              >
                Buscar também por Nome/Tag (Deezer + iTunes)
              </button>
            )}
          </div>
        )}

        {/* Resultados */}
        <div className="max-h-64 overflow-y-auto space-y-2 pr-0.5">
          {candidates.map((c, idx) => {
            const label = `${c.artista} - ${c.titulo}`;
            return (
              <div
                key={`${c.fonte}-${label}-${idx}`}
                className="p-2.5 rounded-xl bg-white/[0.04] border border-white/10 hover:border-serato-cyan/40 transition flex gap-2.5"
              >
                {c.capa ? (
                  <img src={c.capa} alt={c.titulo} className="w-11 h-11 rounded-lg object-cover shrink-0 border border-white/10" />
                ) : (
                  <div className="w-11 h-11 rounded-lg bg-slate-800 flex items-center justify-center shrink-0">
                    <Disc className="w-5 h-5 text-slate-500" />
                  </div>
                )}
                <div className="min-w-0 flex-1">
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-serato-cyan/15 text-serato-cyan">
                      {c.fonte} · {c.confianca}%
                    </span>
                    {c.duracao_seg > 0 && (
                      <span className="text-[10px] font-mono text-slate-400">
                        {Math.floor(c.duracao_seg / 60)}:{String(c.duracao_seg % 60).padStart(2, '0')}
                      </span>
                    )}
                  </div>
                  <div className="text-xs font-bold text-white truncate mt-1" title={c.artista}>{c.artista}</div>
                  <div className="text-[11px] text-emerald-300 truncate" title={c.titulo}>{c.titulo}</div>
                  {(c.album || c.ano) && (
                    <div className="text-[10px] text-slate-400 truncate">
                      {c.album}{c.ano ? ` (${c.ano})` : ''}
                    </div>
                  )}
                  <div className="flex items-center gap-1.5 mt-2">
                    <button
                      type="button"
                      onClick={() => copyCandidate(c)}
                      className="px-2 py-0.5 rounded bg-white/5 hover:bg-white/10 text-[10px] text-slate-200 border border-white/10 flex items-center gap-1 cursor-pointer"
                    >
                      {copiedKey === label ? <Check className="w-3 h-3 text-emerald-400" /> : <Copy className="w-3 h-3" />}
                      <span>Copiar</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => applyToBlocks(c)}
                      className="px-2 py-0.5 rounded bg-amber-500/20 hover:bg-amber-500/30 text-[10px] font-semibold text-amber-300 border border-amber-500/40 flex items-center gap-1 cursor-pointer"
                      title="Preenche Artista e Título nos bloquinhos desta faixa em Minhas Crates"
                    >
                      <Sparkles className="w-3 h-3" />
                      <span>Aplicar nos Bloquinhos</span>
                      <ArrowRight className="w-2.5 h-2.5" />
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>

        {engineInfo && (
          <div className="text-[10px] font-mono text-slate-500 flex items-center justify-between pt-1 border-t border-white/5">
            <span>Motores: Deezer · iTunes{engineInfo.fpcalc ? ' · fpcalc' : ''}{engineInfo.shazam ? ' · Shazam' : ''}</span>
            <span>{engineInfo.acoustid ? 'AcoustID OK' : 'AcoustID opcional'}</span>
          </div>
        )}
      </div>
    </div>
  );
};

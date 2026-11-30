import { useEffect, useRef } from 'react';

export function isTauriEnv(): boolean {
  return (
    typeof window !== 'undefined' &&
    ('__TAURI_INTERNALS__' in window || '__TAURI__' in window)
  );
}

export async function tauriInvoke<T>(
  cmd: string,
  args?: Record<string, unknown>
): Promise<T> {
  if (!isTauriEnv()) {
    throw new Error(`Comando Tauri '${cmd}' indisponível fora do ambiente desktop.`);
  }
  const { invoke } = await import('@tauri-apps/api/core');
  return invoke<T>(cmd, args);
}

export async function tauriInvokeJson<T = Record<string, unknown>>(
  cmd: string,
  args?: Record<string, unknown>
): Promise<T> {
  const raw = await tauriInvoke<string>(cmd, args);
  if (!raw || !raw.trim()) {
    throw new Error(`O comando '${cmd}' retornou resposta vazia.`);
  }
  try {
    return JSON.parse(raw) as T;
  } catch {
    throw new Error(`Resposta JSON inválida de '${cmd}': ${raw.slice(0, 160)}`);
  }
}

export async function pickDirectory(
  title: string,
  defaultPath?: string
): Promise<string | null> {
  if (!isTauriEnv()) return null;
  const { open } = await import('@tauri-apps/plugin-dialog');
  const selected = await open({
    directory: true,
    multiple: false,
    defaultPath,
    title,
  });
  return typeof selected === 'string' && selected.trim() ? selected : null;
}

export function useTauriEvent<T>(
  eventName: string,
  handler: (payload: T) => void
): void {
  const handlerRef = useRef(handler);
  handlerRef.current = handler;

  useEffect(() => {
    if (!isTauriEnv()) return;
    let cancelled = false;
    let unlisten: (() => void) | undefined;

    import('@tauri-apps/api/event')
      .then(({ listen }) =>
        listen<T>(eventName, (event) => {
          if (!cancelled) {
            handlerRef.current(event.payload);
          }
        })
      )
      .then((fn) => {
        if (cancelled) {
          fn();
        } else {
          unlisten = fn;
        }
      })
      .catch(() => {});

    return () => {
      cancelled = true;
      if (unlisten) unlisten();
    };
  }, [eventName]);
}

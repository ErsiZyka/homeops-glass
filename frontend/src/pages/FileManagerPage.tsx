import React, { useCallback, useEffect, useState } from "react";
import {
  Folder,
  FileText,
  FilePlus2,
  Upload,
  Download,
  FolderPlus,
  Trash2,
  ArrowUp,
  Save,
  X,
} from "lucide-react";
import { apiFetch, apiUpload } from "../lib/api";
import { ConfirmModal } from "../components/ConfirmModal";
import type { FileEntry, FileRoot } from "../types";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function FileManagerPage({ onToast }: { onToast: (msg: string) => void }) {
  const [roots, setRoots] = useState<FileRoot[]>([]);
  const [currentPath, setCurrentPath] = useState("");
  const [parentPath, setParentPath] = useState("");
  const [entries, setEntries] = useState<FileEntry[]>([]);
  const [editor, setEditor] = useState<{ path: string; name: string; content: string } | null>(null);
  const [mkdirName, setMkdirName] = useState("");
  const [mkdirOpen, setMkdirOpen] = useState(false);
  const [newFileName, setNewFileName] = useState("");
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<FileEntry | null>(null);
  const [saving, setSaving] = useState(false);

  const loadDir = useCallback(
    async (targetPath: string) => {
      try {
        const res = await apiFetch<{ path: string; parent: string; entries: FileEntry[] }>(
          `/api/files/list?path=${encodeURIComponent(targetPath)}`
        );
        setCurrentPath(res.path);
        setParentPath(res.parent);
        setEntries(res.entries);
      } catch (err) {
        onToast(err instanceof Error ? err.message : "Errore lettura directory");
      }
    },
    [onToast]
  );

  useEffect(() => {
    apiFetch<{ roots: FileRoot[] }>("/api/files/roots")
      .then((res) => {
        setRoots(res.roots);
        if (res.roots.length > 0) void loadDir(res.roots[0].path);
      })
      .catch((err) => onToast(err instanceof Error ? err.message : "Errore lettura root"));
  }, [loadDir, onToast]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setEditor(null);
        setMkdirOpen(false);
        setNewFileOpen(false);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  async function openFile(entry: FileEntry) {
    if (entry.is_dir) {
      await loadDir(entry.path);
      return;
    }
    try {
      const res = await apiFetch<{ path: string; name: string; content: string }>(
        `/api/files/read?path=${encodeURIComponent(entry.path)}`
      );
      setEditor(res);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "File non modificabile inline");
    }
  }

  async function saveEditor() {
    if (!editor || saving) return;
    setSaving(true);
    try {
      await apiFetch("/api/files/write", {
        method: "PUT",
        body: JSON.stringify({ path: editor.path, content: editor.content }),
      });
      onToast(`File '${editor.name}' salvato`);
      setEditor(null);
      await loadDir(currentPath);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore salvataggio");
    } finally {
      setSaving(false);
    }
  }

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("directory", currentPath);
    fd.append("file", file);
    try {
      await apiUpload("/api/files/upload", fd);
      onToast(`Caricato '${file.name}'`);
      await loadDir(currentPath);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore caricamento");
    } finally {
      e.target.value = "";
    }
  }

  async function handleMkdir(e: React.FormEvent) {
    e.preventDefault();
    if (!mkdirName.trim()) return;
    const sep = currentPath.includes("\\") ? "\\" : "/";
    const full = `${currentPath}${currentPath.endsWith(sep) ? "" : sep}${mkdirName.trim()}`;
    try {
      await apiFetch("/api/files/mkdir", {
        method: "POST",
        body: JSON.stringify({ path: full }),
      });
      onToast(`Cartella '${mkdirName}' creata`);
      setMkdirOpen(false);
      setMkdirName("");
      await loadDir(currentPath);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore creazione cartella");
    }
  }

  async function handleNewFile(e: React.FormEvent) {
    e.preventDefault();
    const cleanName = newFileName.trim();
    if (!cleanName || cleanName.includes("/") || cleanName.includes("\\")) {
      onToast("Inserisci un nome file valido");
      return;
    }
    const sep = currentPath.includes("\\") ? "\\" : "/";
    const full = `${currentPath}${currentPath.endsWith(sep) ? "" : sep}${cleanName}`;
    try {
      await apiFetch("/api/files/write", {
        method: "PUT",
        body: JSON.stringify({ path: full, content: "" }),
      });
      setNewFileOpen(false);
      setNewFileName("");
      await loadDir(currentPath);
      setEditor({ path: full, name: cleanName, content: "" });
      onToast(`File '${cleanName}' creato`);
    } catch (err) {
      onToast(err instanceof Error ? err.message : "Errore creazione file");
    }
  }

  async function handleConfirmDelete(stepUpToken?: string) {
    if (!deleteTarget) return;
    await apiFetch(`/api/files/delete?path=${encodeURIComponent(deleteTarget.path)}`, {
      method: "DELETE",
      stepUpToken,
    });
    onToast(`Eliminato '${deleteTarget.name}'`);
    setDeleteTarget(null);
    await loadDir(currentPath);
  }

  const isRoot = !currentPath || roots.some((r) => r.path === currentPath);
  const activeRootId = roots
    .filter((r) => {
      const sep = r.path.includes("\\") ? "\\" : "/";
      return currentPath === r.path || currentPath.startsWith(r.path + sep);
    })
    .sort((a, b) => b.path.length - a.path.length)[0]?.id;

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="glass-panel rounded-[22px] p-4 flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2 text-xs min-w-0">
          <div className="inline-flex flex-wrap rounded-full glass-inner p-1">
            {roots.map((r) => (
              <button
                key={r.id}
                type="button"
                onClick={() => void loadDir(r.path)}
                className={`px-3 py-1 rounded-full transition-all ${
                  activeRootId === r.id ? "glass-pill text-white" : "text-zinc-400"
                }`}
              >
                {r.name}
              </button>
            ))}
          </div>
          {!isRoot && (
            <button
              type="button"
              onClick={() => void loadDir(parentPath)}
              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full glass-pill"
            >
              <ArrowUp className="w-3.5 h-3.5" />
              <span>Su</span>
            </button>
          )}
          <span className="font-mono text-zinc-400 truncate max-w-full sm:max-w-md">{currentPath}</span>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <button
            type="button"
            data-testid="newfile-open-btn"
            onClick={() => setNewFileOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill"
          >
            <FilePlus2 className="w-3.5 h-3.5" />
            <span>Nuovo File</span>
          </button>
          <button
            type="button"
            data-testid="mkdir-open-btn"
            onClick={() => setMkdirOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full glass-pill"
          >
            <FolderPlus className="w-3.5 h-3.5" />
            <span>Nuova Cartella</span>
          </button>
          <label className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-full glass-cta font-medium cursor-pointer">
            <Upload className="w-3.5 h-3.5" />
            <span>Carica File</span>
            <input type="file" className="hidden" onChange={handleUpload} />
          </label>
        </div>
      </div>

      {/* Directory Listing */}
      <div className="glass-panel rounded-[22px] overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-white/10 text-zinc-400">
                <th className="py-3 px-5 font-medium">Nome</th>
                <th className="py-3 px-4 font-medium">Dimensione</th>
                <th className="py-3 px-4 font-medium">Modificato</th>
                <th className="py-3 px-5 font-medium text-right">Azioni</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-white/10">
              {entries.length === 0 ? (
                <tr>
                  <td colSpan={4} className="py-8 text-center text-zinc-500">
                    Cartella vuota.
                  </td>
                </tr>
              ) : (
                entries.map((e) => (
                  <tr
                    key={e.path}
                    data-testid={`file-row-${e.name}`}
                    className="hover:bg-white/[0.03] transition-colors"
                  >
                    <td className="py-3 px-5">
                      <button
                        type="button"
                        onClick={() => void openFile(e)}
                        className="inline-flex items-center gap-2.5 text-left hover:text-sky-300"
                      >
                        {e.is_dir ? (
                          <Folder className="w-4 h-4 text-sky-400" />
                        ) : (
                          <FileText className="w-4 h-4 text-zinc-400" />
                        )}
                        <span className="font-mono font-medium">{e.name}</span>
                      </button>
                    </td>
                    <td className="py-3 px-4 font-mono tabular-nums text-zinc-400">
                      {e.is_dir ? "—" : formatBytes(e.size_bytes)}
                    </td>
                    <td className="py-3 px-4 font-mono text-zinc-400">
                      {e.modified_at.replace("T", " ")}
                    </td>
                    <td className="py-3 px-5 text-right whitespace-nowrap space-x-1.5">
                      {!e.is_dir && (
                        <a
                          href={`/api/files/download?path=${encodeURIComponent(e.path)}`}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full glass-pill"
                        >
                          <Download className="w-3 h-3" />
                          <span>Scarica</span>
                        </a>
                      )}
                      <button
                        type="button"
                        aria-label={`Elimina ${e.name}`}
                        data-testid={`delete-file-${e.name}`}
                        onClick={() => setDeleteTarget(e)}
                        className="p-1.5 rounded-full glass-pill text-zinc-400 hover:text-rose-300"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Inline Editor Modal */}
      {editor && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label={`Modifica ${editor.name}`}
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setEditor(null)} />
          <div className="relative z-10 w-full max-w-3xl rounded-[26px] glass-modal p-6 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="font-mono text-sm font-semibold truncate">{editor.path}</div>
              <button
                type="button"
                aria-label="Chiudi editor"
                onClick={() => setEditor(null)}
                className="p-1.5 rounded-full glass-pill"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <textarea
              rows={18}
              value={editor.content}
              onChange={(e) => setEditor({ ...editor, content: e.target.value })}
              className="w-full p-4 rounded-2xl glass-inner font-mono text-xs text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
            />
            <div className="flex justify-end gap-2 text-xs">
              <button type="button" onClick={() => setEditor(null)} className="px-4 py-2 rounded-full glass-pill">
                Annulla
              </button>
              <button
                type="button"
                disabled={saving}
                onClick={() => void saveEditor()}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full glass-cta font-medium disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                <span>{saving ? "Salvataggio..." : "Salva Modifiche"}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Mkdir Modal */}
      {mkdirOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Nuova Cartella"
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setMkdirOpen(false)} />
          <form onSubmit={handleMkdir} className="relative z-10 w-full max-w-sm rounded-[24px] glass-modal p-6 space-y-4">
            <h3 className="text-sm font-semibold">Nuova Cartella</h3>
            <input
              required
              autoFocus
              placeholder="nome-cartella"
              value={mkdirName}
              onChange={(e) => setMkdirName(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-xs font-mono text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
            />
            <div className="flex justify-end gap-2 text-xs">
              <button type="button" onClick={() => setMkdirOpen(false)} className="px-3.5 py-2 rounded-full glass-pill">
                Annulla
              </button>
              <button type="submit" className="px-4 py-2 rounded-full glass-cta font-medium">
                Crea
              </button>
            </div>
          </form>
        </div>
      )}

      {/* New File Modal */}
      {newFileOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Nuovo File"
        >
          <div className="fixed inset-0 bg-black/60 backdrop-blur-md" onClick={() => setNewFileOpen(false)} />
          <form onSubmit={handleNewFile} className="relative z-10 w-full max-w-sm rounded-[24px] glass-modal p-6 space-y-4">
            <h3 className="text-sm font-semibold">Nuovo File</h3>
            <input
              required
              autoFocus
              placeholder="es. config.yaml, note.txt"
              value={newFileName}
              onChange={(e) => setNewFileName(e.target.value)}
              className="w-full px-3.5 py-2.5 rounded-2xl glass-inner text-xs font-mono text-zinc-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-sky-400/60"
            />
            <div className="flex justify-end gap-2 text-xs">
              <button type="button" onClick={() => setNewFileOpen(false)} className="px-3.5 py-2 rounded-full glass-pill">
                Annulla
              </button>
              <button type="submit" className="px-4 py-2 rounded-full glass-cta font-medium">
                Crea & Modifica
              </button>
            </div>
          </form>
        </div>
      )}

      <ConfirmModal
        open={Boolean(deleteTarget)}
        title="Elimina File / Cartella"
        message={`Confermi l'eliminazione definitiva di '${deleteTarget?.name}'?`}
        confirmLabel="Elimina"
        requireStepUp
        stepUpAction="file_delete"
        stepUpResource={deleteTarget?.path || "*"}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={handleConfirmDelete}
      />
    </div>
  );
}

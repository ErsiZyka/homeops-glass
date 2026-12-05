import { describe, it, expect, vi, beforeEach } from "vitest";
import "@testing-library/jest-dom/vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { LoginPage } from "../components/LoginPage";
import { StatusPill } from "../components/GlassPrimitives";
import { CommandPalette } from "../components/CommandPalette";
import { ConfirmModal } from "../components/ConfirmModal";
import { SecurityAgentsPage } from "../pages/SecurityAgentsPage";

describe("MI9 Control Frontend Components", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders StatusPill states cleanly", () => {
    const { rerender } = render(<StatusPill status="running" />);
    expect(screen.getByText("Attivo")).toBeInTheDocument();

    rerender(<StatusPill status="exited" />);
    expect(screen.getByText("Fermo")).toBeInTheDocument();
  });

  it("renders LoginPage and submits credentials", async () => {
    const mockFetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({
        authenticated: true,
        username: "admin",
        server_name: "MI9-Ubuntu",
        mode: "demo",
        default_password_warning: true,
      }),
    });
    vi.stubGlobal("fetch", mockFetch);

    const onSuccess = vi.fn();
    render(<LoginPage onSuccess={onSuccess} />);

    fireEvent.change(screen.getByPlaceholderText("Password dal file .env"), {
      target: { value: "changeme-mi9" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Sblocca Server/i }));

    await vi.waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(mockFetch).toHaveBeenCalledWith(
      "/api/auth/login",
      expect.objectContaining({ method: "POST" })
    );
  });

  it("filters CommandPalette actions and triggers navigation", () => {
    const onNav = vi.fn();
    const onClose = vi.fn();
    render(
      <CommandPalette
        open={true}
        onClose={onClose}
        onNavigate={onNav}
        extraActions={[]}
      />
    );

    const input = screen.getByPlaceholderText(/Vai a sezione/i);
    fireEvent.change(input, { target: { value: "File Manager" } });
    fireEvent.click(screen.getByText(/Apri File Manager/i));

    expect(onNav).toHaveBeenCalledWith("files");
    expect(onClose).toHaveBeenCalled();
  });

  it("requires explicit confirmation on ConfirmModal", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmModal
        open={true}
        title="Elimina File"
        message="Sei sicuro?"
        confirmLabel="Elimina ora"
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    );
    fireEvent.click(screen.getByText("Elimina ora"));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("loads scoped tokens & audit logs in SecurityAgentsPage", async () => {
    const mockFetch = vi.fn().mockImplementation(async (url: string) => {
      if (url.includes("/api/security/scopes")) {
        return { ok: true, status: 200, json: async () => ({ scopes: ["server:read", "projects:deploy"] }) };
      }
      if (url.includes("/api/security/tokens")) {
        return { ok: true, status: 200, json: async () => ({ tokens: [] }) };
      }
      return { ok: true, status: 200, json: async () => ({ logs: [] }) };
    });
    vi.stubGlobal("fetch", mockFetch);

    render(<SecurityAgentsPage onToast={vi.fn()} />);
    await screen.findByText(/server:read/i);
    expect(screen.getByText(/Configurazioni MCP & CLI/i)).toBeInTheDocument();
  });
});

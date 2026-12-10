import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";

import { tr } from "@/test/render";

import { OneTimeLinkDialog, type OneTimeLink } from "./OneTimeLinkDialog";

const LINK: OneTimeLink = {
  kind: "invitation",
  link: "https://deco.example/console/invite/abc123",
  expiresAt: "2026-12-17T10:00:00Z",
  recipient: "ana@x.test",
};

function Harness() {
  const [value, setValue] = useState<OneTimeLink | null>(LINK);
  return (
    <OneTimeLinkDialog value={value} onClose={() => setValue(null)} formatExpiry={() => "17 dic 2026"} />
  );
}

describe("diálogo de link de un solo uso", () => {
  it("copia el link con confirmación y, al cerrar, no se puede volver a ver", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<Harness />);

    expect(screen.getByRole("heading", { name: tr("link.title.invitation") })).toBeInTheDocument();
    expect(screen.getByText(tr("link.description.invitation", { email: "ana@x.test" }))).toBeInTheDocument();
    expect(screen.getByText(tr("link.once", { expires: "17 dic 2026" }))).toBeInTheDocument();
    expect(screen.getByDisplayValue(LINK.link)).toBeInTheDocument();
    // Sin navigator.share (escritorio) no hay "Compartir"
    expect(screen.queryByRole("button", { name: tr("link.share") })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: tr("link.copy") }));
    expect(writeText).toHaveBeenCalledWith(LINK.link);
    expect(await screen.findByRole("button", { name: tr("link.copied") })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: tr("link.done") }));
    expect(screen.queryByDisplayValue(LINK.link)).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("en el celular ofrece Compartir (navigator.share)", async () => {
    const user = userEvent.setup();
    const share = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "share", { value: share, configurable: true });
    render(<Harness />);
    await user.click(screen.getByRole("button", { name: tr("link.share") }));
    expect(share).toHaveBeenCalledWith({ title: tr("link.share_title.invitation"), url: LINK.link });
    Reflect.deleteProperty(navigator, "share");
  });

  it("Esc lo cierra", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

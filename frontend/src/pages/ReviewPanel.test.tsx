import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen } from "@testing-library/react";
import { ReviewPanel } from "./ReviewPanel";

function mount(available: boolean, reply = {}) {
  const send = vi.fn(async () => new Response(JSON.stringify(reply), { headers: { "content-type": "application/json" } }));
  vi.stubGlobal("fetch", send);
  const checks = [
    { code: "sample", evidence: "Small sample", experiment: "Get more data" },
    { code: "costs", evidence: "Fees paid", experiment: "Stress fills" },
  ];
  render(<QueryClientProvider client={new QueryClient()}>
    <ReviewPanel id="abc" review={{ checks, available }} />
  </QueryClientProvider>);
  return send;
}

afterEach(() => vi.unstubAllGlobals());

test("local review needs no provider or requests", () => {
  const send = mount(false);
  expect(screen.getByText("Small sample")).toBeInTheDocument();
  expect(screen.queryByRole("button")).toBeNull();
  expect(send).not.toHaveBeenCalled();
});

test("explicit review sends just the selected goal to Pm5 and preserves all checks", async () => {
  const send = mount(true, { status: "ok", priority: "costs" });
  const focus = screen.getByLabelText("Review focus");
  fireEvent.change(focus, { target: { value: "costs" } });
  expect(send).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button"));
  expect(await screen.findByText(/AI priority/)).toHaveTextContent("costs");
  expect(screen.getByText("Small sample")).toBeInTheDocument();
  expect(send).toHaveBeenCalledTimes(1);
  expect(send).toHaveBeenCalledWith("/api/backtests/abc/review", expect.objectContaining({
    method: "POST", body: JSON.stringify({ goal: "costs" }),
  }));
  fireEvent.change(focus, { target: { value: "downside" } });
  expect(screen.queryByText(/AI priority/)).toBeNull();
});

test("provider failure leaves the local evidence visible", async () => {
  const send = mount(true, { status: "unavailable" });
  fireEvent.click(screen.getByRole("button"));
  expect(await screen.findByText(/AI unavailable/)).toBeInTheDocument();
  expect(screen.getByText("Fees paid")).toBeInTheDocument();
  expect(send).toHaveBeenCalledTimes(1);
});

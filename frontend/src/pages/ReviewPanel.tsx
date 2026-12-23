import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Api } from "@/services/api";
import type { ReplayReview, ReviewGoal } from "@/types/api";

export function ReviewPanel({ id, review }: { id: string; review: ReplayReview }) {
  const [goal, setGoal] = useState<ReviewGoal>("robustness");
  const model = useMutation({ mutationFn: () => Api.reviewBacktest(id, goal), retry: false });
  const result = model.data;
  const highlight = result?.status === "ok" ? result.priority : null;
  return (
    <section className="mb-5 rounded-xl border border-line bg-surf-2/30 p-4 text-[13px]" aria-label="Replay review">
      <h3 className="font-semibold text-tx-hi">Paper replay checks</h3>
      <p className="mt-1 text-xs text-tx-mid">Calculated locally. The later period is the final time split of this run.</p>
      <ul className="my-2 divide-y divide-line" aria-live="polite">
        {review.checks.map((check) => (
          <li key={check.code} className="py-2">
            {highlight === check.code && <p className="mb-1 font-semibold text-amber">AI priority · {goal}</p>}
            <p className="text-tx-hi">{check.evidence}</p>
            <p className="text-tx-mid">{check.experiment}</p>
          </li>
        ))}
      </ul>
      {review.available && <>
        <p className="mb-2 text-xs text-tx-mid">
          Optional review sends summary metrics and check options to OpenAI. API charges may apply.
          It can highlight one test and cannot trade or change settings.
        </p>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Review focus" value={goal} disabled={model.isPending}
            onChange={(e) => { model.reset(); setGoal(e.target.value as ReviewGoal); }}
            className="rounded-lg border border-line bg-surf-1 px-2 py-1.5 text-tx-hi">
            <option value="robustness">Repeatability</option>
            <option value="costs">Execution costs</option>
            <option value="downside">Downside risk</option>
          </select>
          <Button size="sm" loading={model.isPending} disabled={!!highlight || result?.status === "limit"}
            onClick={() => model.mutate()}>Ask AI to prioritize</Button>
        </div>
        <div role="status" className="mt-2 text-xs text-amber">
          {result?.status === "limit" ? "Daily review limit reached. Local checks are still available."
            : model.isError || (result && result.status !== "ok") ? "AI unavailable. Local checks are still available." : null}
        </div>
      </>}
    </section>
  );
}

import React, { useState } from "react";
import { HelpCircle, Send, Sparkles, Loader2 } from "lucide-react";
import type { ClarificationRequest } from "../types";

interface ClarificationCardProps {
  clarification: ClarificationRequest;
  isSubmitting: boolean;
  onSubmit: (answer: string) => void;
}

export const ClarificationCard: React.FC<ClarificationCardProps> = ({
  clarification,
  isSubmitting,
  onSubmit,
}) => {
  const [customAnswer, setCustomAnswer] = useState("");

  const handleSubmitForm = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = customAnswer.trim();
    if (!trimmed || isSubmitting) return;
    onSubmit(trimmed);
    setCustomAnswer("");
  };

  return (
    <div className="my-4 rounded-xl border border-amber-500/40 bg-gradient-to-br from-amber-950/35 via-slate-900/95 to-indigo-950/30 p-4 shadow-lg shadow-amber-950/20">
      <div className="flex items-start gap-3">
        <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-amber-500/40 bg-amber-500/15 text-amber-300">
          <HelpCircle className="h-5 w-5" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/40 bg-amber-500/15 px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wide text-amber-300">
              <Sparkles className="h-3 w-3" />
              Human-in-the-Loop Clarification
            </span>
            <span className="text-[11px] text-slate-400">
              Execution paused at LangGraph interrupt
            </span>
          </div>

          <p className="mt-2.5 text-sm font-medium leading-relaxed text-slate-100 whitespace-pre-wrap">
            {clarification.question}
          </p>

          {clarification.options && clarification.options.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-2">
              {clarification.options.map((option, idx) => (
                <button
                  key={`${option}-${idx}`}
                  type="button"
                  disabled={isSubmitting}
                  onClick={() => onSubmit(option)}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-amber-400/35 bg-slate-900/80 px-3 py-1.5 text-xs font-medium text-amber-100 transition hover:border-amber-400 hover:bg-amber-500/20 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <span className="flex h-4 w-4 items-center justify-center rounded bg-amber-500/20 font-mono text-[10px] text-amber-300">
                    {idx + 1}
                  </span>
                  <span>{option}</span>
                </button>
              ))}
            </div>
          )}

          <form onSubmit={handleSubmitForm} className="mt-3.5 flex gap-2">
            <input
              type="text"
              value={customAnswer}
              onChange={(e) => setCustomAnswer(e.target.value)}
              disabled={isSubmitting}
              placeholder="Or type a custom response to resume execution..."
              className="flex-1 rounded-lg border border-slate-700/90 bg-slate-950/90 px-3 py-2 text-xs text-slate-100 placeholder:text-slate-500 focus:border-amber-400/70 focus:outline-none focus:ring-1 focus:ring-amber-400/40 disabled:opacity-50"
            />
            <button
              type="submit"
              disabled={!customAnswer.trim() || isSubmitting}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-2 text-xs font-semibold text-slate-950 transition hover:bg-amber-400 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>Resuming...</span>
                </>
              ) : (
                <>
                  <Send className="h-3.5 w-3.5" />
                  <span>Resume</span>
                </>
              )}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
};

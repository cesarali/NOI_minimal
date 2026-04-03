import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { j } from "../../api/base";

type BenchmarkLanguage = "en" | "de";

type BenchmarkItem = {
  id: string;
  question: string;
};

type BenchmarksResponse = {
  catalog_name: string;
  total_questions: number;
  language: BenchmarkLanguage;
  items: BenchmarkItem[];
};

export default function BenchmarksPanel() {
  const [language, setLanguage] = useState<BenchmarkLanguage>("en");

  const benchmarksQuery = useQuery({
    queryKey: ["artchat", "benchmarks", language],
    queryFn: () =>
      j<BenchmarksResponse>(fetch(`/api/benchmarks/questions?lang=${language}`)),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const tabButtonStyle = (isActive: boolean) =>
    isActive
      ? {
          background: "rgba(255,255,255,0.12)",
          borderColor: "rgba(255,255,255,0.35)",
        }
      : undefined;

  return (
    <div style={{ display: "grid", gap: "8px" }}>
      <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
        <span style={{ fontSize: "12px", color: "var(--muted)" }}>Language</span>
        <button className="btn" onClick={() => setLanguage("en")} style={tabButtonStyle(language === "en")}>
          English
        </button>
        <button className="btn" onClick={() => setLanguage("de")} style={tabButtonStyle(language === "de")}>
          German
        </button>
      </div>

      {benchmarksQuery.isLoading && (
        <div style={{ fontSize: "12px", color: "var(--muted)" }}>Loading benchmarks...</div>
      )}
      {benchmarksQuery.isError && (
        <div style={{ fontSize: "12px", color: "var(--muted)" }}>
          Failed to load benchmarks.
        </div>
      )}

      {benchmarksQuery.data && (
        <>
          <div style={{ fontSize: "12px", color: "var(--muted)" }}>
            {benchmarksQuery.data.catalog_name} | {benchmarksQuery.data.total_questions} questions
          </div>
          <div style={{ overflow: "auto", maxHeight: "480px", border: "1px solid var(--border)", borderRadius: "8px" }}>
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: "120px" }}>ID</th>
                  <th>Question ({benchmarksQuery.data.language.toUpperCase()})</th>
                </tr>
              </thead>
              <tbody>
                {benchmarksQuery.data.items.map((item) => (
                  <tr key={item.id}>
                    <td>{item.id}</td>
                    <td>{item.question}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}

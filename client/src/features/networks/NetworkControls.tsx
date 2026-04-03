import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { fetchNetworkPresets, fetchRelationFacets } from "../../api/networksV2";
import { useNetworks } from "../../state/networkStore";

const CUSTOM_PRESET = "__custom__";

export default function NetworkControls() {
  const {
    preset,
    relKeep,
    seedN,
    requireImages,
    setPreset,
    setRelKeep,
    setSeedN,
    setRequireImages,
  } = useNetworks();

  const presetsQ = useQuery({
    queryKey: ["v2", "network-presets"],
    queryFn: fetchNetworkPresets,
  });

  const relationsQ = useQuery({
    queryKey: ["v2", "network-relations"],
    queryFn: () => fetchRelationFacets(50),
  });

  useEffect(() => {
    if (!preset && presetsQ.data?.length) {
      setPreset(presetsQ.data[0].name);
    }
  }, [preset, presetsQ.data, setPreset]);

  const usingPreset = Boolean(preset) && preset !== CUSTOM_PRESET;
  const presetValue = preset ?? CUSTOM_PRESET;

  const toggleRelation = (rel: string) => {
    if (relKeep.includes(rel)) {
      setRelKeep(relKeep.filter((item) => item !== rel));
    } else {
      setRelKeep([...relKeep, rel]);
    }
  };

  return (
    <div>
      <div style={{ fontWeight: 600 }}>Network Preset</div>
      <select
        className="input"
        value={presetValue}
        onChange={(event) => setPreset(event.target.value)}
        style={{ width: "100%" }}
      >
        <option value={CUSTOM_PRESET}>Custom</option>
        {(presetsQ.data ?? []).map((item) => (
          <option key={item.name} value={item.name}>
            {item.description ?? item.name}
          </option>
        ))}
      </select>
      {presetsQ.isLoading && (
        <div style={{ marginTop: "6px", color: "var(--muted)", fontSize: "12px" }}>
          Loading presets...
        </div>
      )}
      {presetsQ.isError && (
        <div style={{ marginTop: "6px", color: "var(--muted)", fontSize: "12px" }}>
          Unable to load presets.
        </div>
      )}

      <div style={{ fontWeight: 600, marginTop: "10px" }}>Seed size</div>
      <input
        className="input"
        type="number"
        min={1}
        max={1000}
        value={seedN}
        onChange={(event) => setSeedN(Number(event.target.value) || 1)}
        style={{ width: "100%" }}
      />

      <label style={{ display: "flex", alignItems: "center", gap: "8px", marginTop: "10px" }}>
        <input
          type="checkbox"
          checked={requireImages}
          onChange={(event) => setRequireImages(event.target.checked)}
        />
        <span>Require images</span>
      </label>

      <div style={{ fontWeight: 600, marginTop: "10px" }}>Relations</div>
      {usingPreset && (
        <div style={{ color: "var(--muted)", fontSize: "12px", marginTop: "4px" }}>
          Using preset relations. Select "Custom" to choose relations manually.
        </div>
      )}
      {relationsQ.isLoading ? (
        <div style={{ color: "var(--muted)", marginTop: "6px" }}>Loading relations...</div>
      ) : relationsQ.isError ? (
        <div style={{ color: "var(--muted)", marginTop: "6px" }}>
          Unable to load relations.
        </div>
      ) : (
        <div style={{ display: "grid", gap: "4px", marginTop: "6px" }}>
          {(relationsQ.data?.items ?? []).map((rel) => (
            <label
              key={rel.value}
              style={{
                display: "flex",
                alignItems: "center",
                gap: "6px",
                opacity: usingPreset ? 0.6 : 1,
              }}
            >
              <input
                type="checkbox"
                disabled={usingPreset}
                checked={relKeep.includes(rel.value)}
                onChange={() => toggleRelation(rel.value)}
              />
              <span>
                <code>{rel.value}</code>{" "}
                <span style={{ color: "var(--muted)" }}>({rel.count})</span>
              </span>
            </label>
          ))}
          {(relationsQ.data?.items?.length ?? 0) === 0 && (
            <div style={{ color: "var(--muted)" }}>No relations available.</div>
          )}
        </div>
      )}
    </div>
  );
}

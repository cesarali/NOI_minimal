import { FormEvent, useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { j } from "../../api/base";
import { useDesigner } from "../../state/designerStore";
import type { LatentArtMetadata, LatentSpaceSelection } from "../../state/designerStore";
import useDebouncedValue from "./useDebouncedValue";

const METADATA_FIELDS: Array<{
  key: keyof LatentArtMetadata;
  label: string;
  placeholder: string;
  type: "text" | "date";
}> = [
  { key: "author", label: "Author", placeholder: "e.g. Ada Lovelace", type: "text" },
  { key: "country", label: "Country", placeholder: "e.g. United Kingdom", type: "text" },
  { key: "institution", label: "Institution", placeholder: "e.g. Royal Society", type: "text" },
  { key: "dateStart", label: "Date start", placeholder: "", type: "date" },
  { key: "dateEnd", label: "Date end", placeholder: "", type: "date" },
];

type SpaceFacetItem = {
  embedding_model: string;
  embedding_rev: string;
  layout: string;
  layout_version?: string | null;
  count: number;
};

type SpacesResponse = {
  layout: string;
  items: SpaceFacetItem[];
  limit: number;
};

type ClassFacetItem = {
  value: string;
  count: number;
};

type ClassesResponse = {
  field: string;
  items: ClassFacetItem[];
  limit: number;
};

const LAYOUT_OPTIONS = ["tsne_2d", "umap_2d"];

const spaceKey = (space: LatentSpaceSelection | SpaceFacetItem) =>
  [
    space.embedding_model,
    space.embedding_rev,
    space.layout_version ?? "__none__",
  ].join("|");

const toSelection = (space: SpaceFacetItem): LatentSpaceSelection => ({
  embedding_model: space.embedding_model,
  embedding_rev: space.embedding_rev,
  layout_version: space.layout_version ?? null,
});

export default function DesignerControls() {
  const {
    metadata: storedMetadata,
    setMetadata: setStoredMetadata,
    selectedLayout,
    selectedSpace,
    selectedClassName,
    setSelectedLayout,
    setSelectedSpace,
    setSelectedClassName,
    setFacetsFailed,
  } = useDesigner();
  const [metadata, setMetadata] = useState(storedMetadata);
  const debouncedLayout = useDebouncedValue(selectedLayout, 200);
  const debouncedSpace = useDebouncedValue(selectedSpace, 200);

  const spacesQ = useQuery({
    queryKey: ["latent-art-spaces", "spaces", debouncedLayout],
    queryFn: () =>
      j<SpacesResponse>(
        fetch(
          `/api/latent-art-spaces/facets/spaces?layout=${encodeURIComponent(
            debouncedLayout
          )}`
        )
      ),
    enabled: Boolean(debouncedLayout),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  const spaces = spacesQ.data?.items ?? [];

  const selectedSpaceKey = selectedSpace ? spaceKey(selectedSpace) : "";

  useEffect(() => {
    if (!spacesQ.data) return;
    if (spaces.length === 0) {
      if (selectedSpace !== null) setSelectedSpace(null);
      return;
    }
    if (!selectedSpace || !spaces.some((space) => spaceKey(space) === selectedSpaceKey)) {
      setSelectedSpace(toSelection(spaces[0]));
    }
  }, [selectedSpace, selectedSpaceKey, setSelectedSpace, spaces, spacesQ.data]);

  useEffect(() => {
    if (spacesQ.isError && selectedSpace !== null) {
      setSelectedSpace(null);
    }
  }, [selectedSpace, setSelectedSpace, spacesQ.isError]);

  useEffect(() => {
    if (selectedClassName !== null) {
      setSelectedClassName(null);
    }
  }, [selectedLayout, selectedSpace, setSelectedClassName]);

  useEffect(() => {
    setMetadata(storedMetadata);
  }, [storedMetadata]);

  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setStoredMetadata(metadata);
  };

  const updateMetadata = (key: keyof LatentArtMetadata, value: string) => {
    setMetadata((prev) => ({ ...prev, [key]: value }));
  };

  const classesQ = useQuery({
    queryKey: [
      "latent-art-spaces",
      "classes",
      debouncedLayout,
      debouncedSpace?.embedding_model ?? "",
      debouncedSpace?.embedding_rev ?? "",
      debouncedSpace?.layout_version ?? "",
    ],
    queryFn: () => {
      const params = new URLSearchParams({ layout: debouncedLayout });
      if (debouncedSpace) {
        params.set("embedding_model", debouncedSpace.embedding_model);
        params.set("embedding_rev", debouncedSpace.embedding_rev);
        if (debouncedSpace.layout_version) {
          params.set("layout_version", debouncedSpace.layout_version);
        }
      }
      return j<ClassesResponse>(
        fetch(`/api/latent-art-spaces/facets/classes?${params.toString()}`)
      );
    },
    enabled: Boolean(debouncedLayout && debouncedSpace && spaces.length > 0),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });

  useEffect(() => {
    if (classesQ.isError && selectedClassName !== null) {
      setSelectedClassName(null);
    }
  }, [classesQ.isError, selectedClassName, setSelectedClassName]);

  useEffect(() => {
    setFacetsFailed(spacesQ.isError || classesQ.isError);
  }, [classesQ.isError, setFacetsFailed, spacesQ.isError]);

  const classes = selectedSpace ? classesQ.data?.items ?? [] : [];
  const classValue = selectedClassName ?? "";
  const layoutDisabled = spacesQ.isFetching;
  const spaceDisabled = spacesQ.isFetching || spacesQ.isError || spaces.length === 0;
  const classDisabled = classesQ.isFetching || classesQ.isError || !selectedSpace;

  const spaceOptions = useMemo(
    () =>
      spaces.map((space) => ({
        key: spaceKey(space),
        label: `${space.embedding_model} | ${space.embedding_rev} | ${
          space.layout_version ?? "—"
        } | (${space.count})`,
      })),
    [spaces]
  );

  return (
    <div style={{ display: "grid", gap: "16px" }}>
      <div>
        <div style={{ fontWeight: 600, marginBottom: "8px" }}>Point cloud</div>

        <label style={{ marginTop: "8px", display: "block" }}>
          <span
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            Layout
            {spacesQ.isFetching && (
              <span style={{ fontSize: "11px", color: "var(--muted)" }}>
                Loading...
              </span>
            )}
          </span>
          <select
            className="input"
            value={selectedLayout}
            onChange={(e) => setSelectedLayout(e.target.value)}
            style={{ width: "100%", marginTop: "4px" }}
            disabled={layoutDisabled}
          >
            {LAYOUT_OPTIONS.map((layout) => (
              <option key={layout} value={layout}>
                {layout}
              </option>
            ))}
          </select>
        </label>

        <label style={{ marginTop: "8px", display: "block" }}>
          <span
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            Space
            {spacesQ.isFetching && (
              <span style={{ fontSize: "11px", color: "var(--muted)" }}>
                Loading...
              </span>
            )}
          </span>
          <select
            className="input"
            value={selectedSpaceKey}
            onChange={(e) => {
              const next = spaces.find((space) => spaceKey(space) === e.target.value);
              setSelectedSpace(next ? toSelection(next) : null);
            }}
            style={{ width: "100%", marginTop: "4px" }}
            disabled={spaceDisabled}
          >
            {selectedSpaceKey === "" && spaceOptions.length > 0 && (
              <option value="" disabled>
                Select a space
              </option>
            )}
            {spaceOptions.length === 0 && (
              <option value="">No spaces</option>
            )}
            {spaceOptions.map((space) => (
              <option key={space.key} value={space.key}>
                {space.label}
              </option>
            ))}
          </select>
        </label>

        <label style={{ marginTop: "8px", display: "block" }}>
          <span
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
            }}
          >
            Class
            {classesQ.isFetching && (
              <span style={{ fontSize: "11px", color: "var(--muted)" }}>
                Loading...
              </span>
            )}
          </span>
          <select
            className="input"
            value={classValue}
            onChange={(e) =>
              setSelectedClassName(e.target.value ? e.target.value : null)
            }
            style={{ width: "100%", marginTop: "4px" }}
            disabled={classDisabled}
          >
            <option value="">All classes</option>
            {classes.map((item) => (
              <option key={item.value} value={item.value}>
                {item.value} ({item.count})
              </option>
            ))}
          </select>
        </label>

        {spacesQ.isError || classesQ.isError ? (
          <div style={{ marginTop: "8px", color: "var(--muted)", fontSize: "12px" }}>
            Facets unavailable. Showing all points.
          </div>
        ) : null}
      </div>

      <form onSubmit={handleSubmit}>
        {METADATA_FIELDS.map(({ key, label, placeholder, type }) => (
          <label key={key} style={{ marginTop: "8px", display: "block" }}>
            {label}
            <input
              className="input"
              value={metadata[key] ?? ""}
              onChange={(e) => updateMetadata(key, e.target.value)}
              style={{ width: "100%", marginTop: "4px" }}
              type={type}
              placeholder={placeholder}
            />
          </label>
        ))}
        <div style={{ marginTop: "12px" }}>
          <button className="btn" type="submit">
            Apply metadata
          </button>
        </div>
      </form>
    </div>
  );
}

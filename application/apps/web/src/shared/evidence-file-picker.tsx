import type { RefObject } from "react";

export const CAMERA_DRAFT_HINT =
  "Camera photos are not saved in unfinished drafts; if you leave before submitting, retake or choose from your photo library.";

export function EvidenceFilePicker({
  fileLabel,
  cameraLabel = "Take a photo",
  multiple = false,
  accept,
  disabled = false,
  fileInputRef,
  cameraInputRef,
  cameraHint,
  onFiles,
}: {
  fileLabel: string;
  cameraLabel?: string;
  multiple?: boolean;
  accept?: string;
  disabled?: boolean;
  fileInputRef?: RefObject<HTMLInputElement | null>;
  cameraInputRef?: RefObject<HTMLInputElement | null>;
  cameraHint?: string;
  onFiles: (files: File[], source: "file" | "camera") => void;
}) {
  return (
    <div className="evidence-file-picker">
      <label className="evidence-file-picker-option">
        <span>{fileLabel}</span>
        <input
          ref={fileInputRef}
          type="file"
          multiple={multiple}
          accept={accept}
          disabled={disabled}
          onChange={(event) => {
            onFiles(Array.from(event.target.files ?? []), "file");
          }}
        />
      </label>
      <label className="evidence-file-picker-option">
        <span>{cameraLabel}</span>
        <input
          ref={cameraInputRef}
          type="file"
          accept="image/*"
          capture="environment"
          disabled={disabled}
          onChange={(event) => {
            const file = event.target.files?.[0];
            onFiles(file ? [file] : [], "camera");
          }}
        />
      </label>
      {cameraHint && <p className="field-hint evidence-file-picker-hint">{cameraHint}</p>}
    </div>
  );
}

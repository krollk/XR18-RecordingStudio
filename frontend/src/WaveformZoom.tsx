import { ZoomIn, ZoomOut } from "lucide-react";
import { MAX_WAVEFORM_ZOOM } from "./waveform-view";

export function WaveformZoom({ zoom, onChange, disabled }: {
  zoom: number;
  onChange: (next: number) => void;
  disabled?: boolean;
}) {
  return <div className="waveform-zoom" role="group" aria-label="Waveform zoom">
    <button type="button" aria-label="Zoom out" title="Zoom out" disabled={disabled || zoom === 1}
      onClick={() => onChange(zoom / 2)}><ZoomOut size={18} aria-hidden="true" /></button>
    <output aria-label="Zoom level">{zoom}×</output>
    <button type="button" aria-label="Zoom in" title="Zoom in" disabled={disabled || zoom === MAX_WAVEFORM_ZOOM}
      onClick={() => onChange(zoom * 2)}><ZoomIn size={18} aria-hidden="true" /></button>
  </div>;
}

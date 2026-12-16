"use client";

import { useEffect, useRef, useState } from "react";
import { Document, Page, pdfjs } from "react-pdf";
import "react-pdf/dist/Page/AnnotationLayer.css";
import "react-pdf/dist/Page/TextLayer.css";

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url,
).toString();

type PdfReaderProps = {
  fileUrl: string;
  busy: boolean;
  pageToNavigate: number | null;
  onPageNavigationComplete: () => void;
  onAskAi: (passage: string) => Promise<void>;
  onAskTeacher: (passage: string) => Promise<void>;
};

export default function PdfReader({
  fileUrl,
  busy,
  pageToNavigate,
  onPageNavigationComplete,
  onAskAi,
  onAskTeacher,
}: PdfReaderProps) {
  const readerRef = useRef<HTMLDivElement>(null);
  const [pageWidth, setPageWidth] = useState(640);
  const [pageCount, setPageCount] = useState(0);
  const [pageNumber, setPageNumber] = useState(1);
  const [selectedPassage, setSelectedPassage] = useState("");

  useEffect(() => {
    const element = readerRef.current;
    if (!element) return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setPageWidth(Math.max(200, Math.floor(entry.contentRect.width - 24)));
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  function captureSelection() {
    const selection = window.getSelection();
    const anchor = selection?.anchorNode;
    const anchorElement = anchor instanceof Element ? anchor : anchor?.parentElement;
    const text = selection?.toString().trim() ?? "";
    if (!anchorElement?.closest(".react-pdf__Page__textContent") || !text) {
      setSelectedPassage("");
      return;
    }
    setSelectedPassage(text.slice(0, 3500));
  }

  const displayedPageNumber =
    pageToNavigate !== null && pageToNavigate >= 1 && pageToNavigate <= pageCount
      ? pageToNavigate
      : pageNumber;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded border bg-slate-100">
      <div className="flex items-center justify-between border-b bg-white px-3 py-2">
        <button
          type="button"
          disabled={displayedPageNumber <= 1}
          onClick={() => {
            setPageNumber(displayedPageNumber - 1);
            setSelectedPassage("");
            onPageNavigationComplete();
          }}
          className="rounded border px-3 py-1 text-sm disabled:opacity-40"
        >
          Previous
        </button>
        <span className="text-sm" aria-live="polite">
          {pageCount ? `Page ${displayedPageNumber} of ${pageCount}` : "Loading pages..."}
        </span>
        <button
          type="button"
          disabled={!pageCount || displayedPageNumber >= pageCount}
          onClick={() => {
            setPageNumber(displayedPageNumber + 1);
            setSelectedPassage("");
            onPageNavigationComplete();
          }}
          className="rounded border px-3 py-1 text-sm disabled:opacity-40"
        >
          Next
        </button>
      </div>
      <div className="relative min-h-0 flex-1 overflow-auto p-3">
        {selectedPassage && (
          <div className="sticky top-0 z-10 mb-3 rounded border bg-white p-3 shadow">
            <p className="mb-2 text-sm font-medium">Selected passage</p>
            <p className="mb-3 max-h-20 overflow-auto whitespace-pre-wrap text-xs opacity-70">
              {selectedPassage}
            </p>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void onAskAi(selectedPassage)}
                className="rounded bg-blue-600 px-3 py-1.5 text-sm text-white disabled:opacity-50"
              >
                Ask AI
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void onAskTeacher(selectedPassage)}
                className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
              >
                I need my teacher
              </button>
            </div>
          </div>
        )}
        <div
          ref={readerRef}
          onMouseUp={captureSelection}
          onTouchEnd={captureSelection}
          className="flex flex-col items-center gap-3"
        >
          <Document
            file={fileUrl}
            onLoadSuccess={({ numPages }) => {
              setPageCount(numPages);
              if (pageToNavigate !== null && pageToNavigate <= numPages) {
                setPageNumber(pageToNavigate);
              } else {
                setPageNumber(1);
                if (pageToNavigate !== null) onPageNavigationComplete();
              }
            }}
            loading={<p className="p-6">Loading PDF pages...</p>}
            error={<p className="p-6 text-red-700">Could not render this PDF. Ask the teacher to upload it again.</p>}
            suspense={false}
          >
            <Page
              key={displayedPageNumber}
              pageNumber={displayedPageNumber}
              width={pageWidth}
              renderTextLayer
              renderAnnotationLayer
              onRenderSuccess={() => {
                if (pageToNavigate !== null && pageToNavigate === displayedPageNumber) {
                  setPageNumber(pageToNavigate);
                  setSelectedPassage("");
                  onPageNavigationComplete();
                }
              }}
            />
          </Document>
        </div>
      </div>
    </div>
  );
}

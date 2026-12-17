"use client";

import Image from "next/image";
import { useEffect, useState } from "react";
import { AnswerSource, getCoursePdfImage } from "@/lib/api";

type AnswerSourcesProps = {
  answer: string;
  courseId: number;
  sources: AnswerSource[];
  onNavigatePage: (courseId: number, pageNumber: number) => void;
};

function SourceImage({
  courseId,
  imagePath,
  caption,
}: {
  courseId: number;
  imagePath: string;
  caption?: string;
}) {
  const [result, setResult] = useState<{
    key: string;
    imageUrl: string | null;
    failed: boolean;
  } | null>(null);
  const key = JSON.stringify([courseId, imagePath]);

  useEffect(() => {
    let active = true;
    let createdUrl: string | null = null;

    getCoursePdfImage(courseId, imagePath)
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        if (active) {
          createdUrl = url;
          setResult({ key, imageUrl: url, failed: false });
        } else {
          URL.revokeObjectURL(url);
        }
      })
      .catch(() => {
        if (active) setResult({ key, imageUrl: null, failed: true });
      });

    return () => {
      active = false;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [courseId, imagePath, key]);

  if (!result || result.key !== key) {
    return <p className="text-xs opacity-70">Loading source image...</p>;
  }
  if (result.failed) return <p className="text-xs opacity-70">Source image unavailable.</p>;
  if (!result.imageUrl) return null;

  return (
    <figure>
      <Image
        src={result.imageUrl}
        alt={caption || imagePath.split("/").pop() || "PDF source image"}
        width={900}
        height={700}
        unoptimized
        className="max-h-80 w-auto max-w-full rounded border object-contain"
      />
      {caption && (
        <figcaption className="mt-1 max-w-prose text-xs italic opacity-75">
          {caption}
        </figcaption>
      )}
    </figure>
  );
}

export default function AnswerSources({
  answer,
  courseId,
  sources,
  onNavigatePage,
}: AnswerSourcesProps) {
  const availablePages = new Set(sources.map((source) => source.page_number));
  const answerParts = answer.split(/(\[Page \d+\])/g);

  return (
    <>
      <p className="my-2 whitespace-pre-wrap">
        {answerParts.map((part, index) => {
          const citation = /^\[Page (\d+)\]$/.exec(part);
          const pageNumber = citation ? Number(citation[1]) : 0;
          if (!citation || !availablePages.has(pageNumber)) return part;
          return (
            <button
              key={`${part}-${index}`}
              type="button"
              onClick={() => onNavigatePage(courseId, pageNumber)}
              className="mx-0.5 inline rounded bg-blue-100 px-1 text-blue-800 underline"
              aria-label={`Open page ${pageNumber} in the PDF`}
            >
              {part}
            </button>
          );
        })}
      </p>
      {sources.length > 0 && (
        <section className="mt-3 space-y-3 border-t pt-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide opacity-70">
            References
          </h3>
          {sources.map((source, index) => (
            <div
              key={`${source.page_number}-${index}`}
              className="space-y-2 rounded bg-slate-50 p-2 text-slate-900"
            >
              <button
                type="button"
                onClick={() => onNavigatePage(courseId, source.page_number)}
                className="text-sm font-medium text-blue-700 underline"
                aria-label={`Open source on page ${source.page_number} in the PDF`}
              >
                Page {source.page_number}
              </button>
              <p className="max-h-24 overflow-auto whitespace-pre-wrap text-xs">
                {source.text}
              </p>
              {source.images.map((imagePath) => (
                <SourceImage
                  key={imagePath}
                  courseId={courseId}
                  imagePath={imagePath}
                  caption={source.image_captions?.[imagePath]}
                />
              ))}
            </div>
          ))}
        </section>
      )}
    </>
  );
}

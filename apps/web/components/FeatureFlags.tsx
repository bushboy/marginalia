"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { featuresOff, getConfig, type FeatureFlags as Flags } from "@/lib/api";

const FeaturesContext = createContext<Flags>(featuresOff);
const ReadyContext = createContext(false);

export function FeatureFlags({ children }: { children: ReactNode }) {
  const [features, setFeatures] = useState<Flags>(featuresOff);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    getConfig()
      .then((config) => {
        if (!cancelled) {
          setFeatures({ ...featuresOff, ...config.features });
          setReady(true);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setFeatures(featuresOff);
          setReady(true);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <ReadyContext.Provider value={ready}>
      <FeaturesContext.Provider value={features}>{children}</FeaturesContext.Provider>
    </ReadyContext.Provider>
  );
}

export function useFeatures() {
  return useContext(FeaturesContext);
}

export function useFeaturesReady() {
  return useContext(ReadyContext);
}

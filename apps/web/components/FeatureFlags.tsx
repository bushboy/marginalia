"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { featuresOff, getConfig, type FeatureFlags as Flags } from "@/lib/api";

const FeaturesContext = createContext<Flags>(featuresOff);

export function FeatureFlags({ children }: { children: ReactNode }) {
  const [features, setFeatures] = useState<Flags>(featuresOff);

  useEffect(() => {
    let cancelled = false;
    getConfig()
      .then((config) => {
        if (!cancelled) {
          setFeatures({ ...featuresOff, ...config.features });
        }
      })
      .catch(() => {
        if (!cancelled) {
          setFeatures(featuresOff);
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return <FeaturesContext.Provider value={features}>{children}</FeaturesContext.Provider>;
}

export function useFeatures() {
  return useContext(FeaturesContext);
}

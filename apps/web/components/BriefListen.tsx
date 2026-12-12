"use client";

import { useEffect, useRef, useState } from "react";
import { notifyAgentStart } from "@/components/AgentActivity";
import { useFeatures } from "@/components/FeatureFlags";
import { createBriefAudio } from "@/lib/api";

const SPEEDS = [1, 1.25, 1.5] as const;

function formatClock(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

export function BriefListen({ briefId }: { briefId: string }) {
  const enabled = useFeatures().audio_brief;
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const utteranceRef = useRef<SpeechSynthesisUtterance | null>(null);
  const timerRef = useRef<number | null>(null);
  const [script, setScript] = useState("");
  const [audioUrl, setAudioUrl] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [playing, setPlaying] = useState(false);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(0);
  const [speed, setSpeed] = useState<(typeof SPEEDS)[number]>(1);
  const [showScript, setShowScript] = useState(false);

  useEffect(() => {
    setScript("");
    setAudioUrl(null);
    setPlaying(false);
    setPosition(0);
    setDuration(0);
    setShowScript(false);
    setError("");
    window.speechSynthesis?.cancel();
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
    return () => {
      window.speechSynthesis?.cancel();
      if (timerRef.current) {
        window.clearInterval(timerRef.current);
      }
    };
  }, [briefId]);

  if (!enabled) {
    return null;
  }

  const browserVoice = Boolean(script) && !audioUrl;

  async function listen() {
    setBusy(true);
    setError("");
    notifyAgentStart();
    try {
      const result = await createBriefAudio(briefId);
      setScript(result.script);
      setAudioUrl(result.audio_url);
      setShowScript(false);
      setPosition(0);
      if (!result.audio_url) {
        const words = result.script.split(/\s+/).filter(Boolean).length;
        setDuration(Math.max(1, (words / 150) * 60));
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The audio could not be prepared.");
    } finally {
      setBusy(false);
    }
  }

  function stopBrowser() {
    window.speechSynthesis?.cancel();
    utteranceRef.current = null;
    if (timerRef.current) {
      window.clearInterval(timerRef.current);
      timerRef.current = null;
    }
  }

  function speakFrom(fraction: number, rate: number) {
    if (!window.speechSynthesis) {
      setError("This browser cannot speak. Read the transcript instead.");
      return;
    }
    stopBrowser();
    const words = script.split(/\s+/).filter(Boolean);
    const start = Math.min(words.length, Math.floor(fraction * words.length));
    const utterance = new SpeechSynthesisUtterance(words.slice(start).join(" "));
    utterance.rate = rate;
    const english = window.speechSynthesis.getVoices().find((voice) => voice.lang.toLowerCase().startsWith("en"));
    if (english) {
      utterance.voice = english;
    }
    const spokenSeconds = Math.max(1, (words.length / 150) * 60 / rate);
    setDuration(spokenSeconds);
    const startedAt = performance.now();
    const origin = fraction * spokenSeconds;
    utterance.onend = () => {
      setPlaying(false);
      setPosition(spokenSeconds);
      if (timerRef.current) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
    };
    utteranceRef.current = utterance;
    window.speechSynthesis.speak(utterance);
    timerRef.current = window.setInterval(() => {
      setPosition(Math.min(spokenSeconds, origin + (performance.now() - startedAt) / 1000));
    }, 200);
  }

  function togglePlay() {
    if (audioUrl && audioRef.current) {
      const audio = audioRef.current;
      audio.playbackRate = speed;
      if (audio.paused) {
        void audio.play();
        setPlaying(true);
      } else {
        audio.pause();
        setPlaying(false);
      }
      return;
    }
    if (playing) {
      stopBrowser();
      setPlaying(false);
      return;
    }
    const fraction = duration > 0 ? Math.min(0.99, position / duration) : 0;
    speakFrom(position > 0 && position < duration ? fraction : 0, speed);
    setPlaying(true);
  }

  function chooseSpeed(next: (typeof SPEEDS)[number]) {
    setSpeed(next);
    if (audioRef.current) {
      audioRef.current.playbackRate = next;
    }
    if (playing && browserVoice) {
      const fraction = duration > 0 ? position / duration : 0;
      speakFrom(fraction, next);
    }
  }

  function seek(next: number) {
    setPosition(next);
    if (audioRef.current && audioUrl) {
      audioRef.current.currentTime = next;
      return;
    }
    if (playing && browserVoice && duration > 0) {
      speakFrom(next / duration, speed);
    }
  }

  return (
    <section className="audio-panel" aria-label="Spoken brief">
      {!script ? (
        <button type="button" className="button primary" onClick={() => void listen()} disabled={busy}>
          {busy ? "Preparing the audio" : "Listen (about 1 min)"}
        </button>
      ) : (
        <div className="audio-player">
          <p className="audio-label">{browserVoice ? "Browser voice" : "AI-generated voice"}</p>
          {audioUrl ? (
            <audio
              ref={audioRef}
              src={audioUrl}
              preload="auto"
              onLoadedMetadata={(event) => setDuration(event.currentTarget.duration || 0)}
              onTimeUpdate={(event) => setPosition(event.currentTarget.currentTime)}
              onEnded={() => setPlaying(false)}
              onPlay={() => setPlaying(true)}
              onPause={() => setPlaying(false)}
            />
          ) : null}
          <div className="audio-controls">
            <button type="button" className="button primary" onClick={togglePlay}>
              {playing ? "Pause" : "Play"}
            </button>
            <input
              className="scrubber"
              type="range"
              min={0}
              max={duration || 0}
              step={0.1}
              value={Math.min(position, duration || 0)}
              aria-label="Position in the brief"
              onChange={(event) => seek(Number(event.target.value))}
            />
            <span className="audio-clock">
              {formatClock(position)} / {formatClock(duration)}
            </span>
            <div className="speed-row" role="group" aria-label="Speed">
              {SPEEDS.map((item) => (
                <button
                  key={item}
                  type="button"
                  className="button secondary speed-button"
                  aria-pressed={speed === item}
                  onClick={() => chooseSpeed(item)}
                >
                  {item}×
                </button>
              ))}
            </div>
            <button
              type="button"
              className="button secondary"
              aria-expanded={showScript}
              onClick={() => setShowScript((current) => !current)}
            >
              Transcript
            </button>
          </div>
          {showScript ? <p className="audio-script">{script}</p> : null}
        </div>
      )}
      {error ? <p className="form-error">{error}</p> : null}
      <p className="confirm-state" aria-live="polite">
        {busy ? "Preparing the spoken brief." : ""}
      </p>
    </section>
  );
}

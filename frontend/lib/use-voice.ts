"use client";

// Speech in and out, using what the browser already has. Nothing is recorded or
// stored by Twiggy. In Chrome, Google turns the speech into text.
import { useCallback, useEffect, useRef, useState, useSyncExternalStore } from "react";

export const LANGUAGES = [
  { code: "en-IN", label: "English" },
  { code: "hi-IN", label: "Hindi" },
  { code: "te-IN", label: "Telugu" },
];

// TypeScript doesn't know this browser feature yet, so we describe what we use.
type Recognition = {
  lang: string;
  interimResults: boolean;
  onresult: (event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void;
  onerror: (event: { error: string }) => void;
  onend: () => void;
  start: () => void;
  abort: () => void;
  stop: () => void;
};
type SpeechWindow = { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };

const recognitionClass = () => {
  const speech = window as unknown as SpeechWindow;
  return speech.SpeechRecognition ?? speech.webkitSpeechRecognition;
};

/** Ask the browser something that the server can't know. The server's answer is "no". */
const useSupport = (check: () => boolean) =>
  useSyncExternalStore(
    () => () => undefined,
    check,
    () => false,
  );

const PROBLEMS: Record<string, string> = {
  "not-allowed": "The microphone is blocked. Allow it for this site in your browser, then try again.",
  "service-not-allowed": "This browser doesn't allow speech here. Type your message instead.",
  "audio-capture": "No microphone was found.",
  "no-speech": "Nothing was heard. Try again a little closer to the microphone.",
  network: "Speech needs an internet connection. Type your message instead.",
  "language-not-supported": "This browser can't understand that language. Choose another one.",
};

/** Microphone to text. The text goes in the message box; the user still presses Send. */
export function useListening(onText: (text: string) => void) {
  const supported = useSupport(() => recognitionClass() !== undefined);
  const [listening, setListening] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const current = useRef<Recognition | null>(null);

  useEffect(() => () => current.current?.abort(), []);

  function start(language: string) {
    const Recognizer = recognitionClass();
    if (!Recognizer || current.current) return;
    const recognition = new Recognizer();
    recognition.lang = language;
    recognition.interimResults = true; // show the words while they are spoken
    recognition.onresult = (event) =>
      onText(
        Array.from(event.results)
          .map((result) => result[0].transcript)
          .join(""),
      );
    recognition.onerror = (event) => {
      // "aborted" is us stopping it.
      if (event.error !== "aborted") setProblem(PROBLEMS[event.error] ?? "Speech didn't work. Type your message instead.");
    };
    recognition.onend = () => {
      current.current = null;
      setListening(false);
    };
    setProblem(null);
    try {
      recognition.start();
    } catch {
      setProblem("Speech didn't work. Type your message instead.");
      return;
    }
    current.current = recognition;
    setListening(true);
  }

  return {
    supported,
    listening,
    problem,
    start,
    stop: () => current.current?.stop(), // keeps the last words
    cancel: () => current.current?.abort(), // drops them: the message was already sent
  };
}

/** Read text aloud, in the language it is written in. */
export function useSpeaking() {
  const supported = useSupport(() => "speechSynthesis" in window);
  const speak = useCallback((text: string) => {
    const speech = new SpeechSynthesisUtterance(forSpeech(text));
    speech.lang = /[\u0c00-\u0c7f]/.test(text) ? "te-IN" : /[\u0900-\u097f]/.test(text) ? "hi-IN" : "en-IN";
    window.speechSynthesis.cancel(); // don't queue behind an older reply
    window.speechSynthesis.speak(speech);
  }, []);
  const silence = useCallback(() => window.speechSynthesis?.cancel(), []);
  useEffect(() => silence, [silence]);
  return { supported, speak, silence };
}

/** "- 2 x Masala Dosa, ₹1,544" sounds better as "2 Masala Dosa, 1544 rupees". */
export const forSpeech = (text: string) =>
  text
    .replace(/^- /gm, "")
    .replace(/(\d+) x /g, "$1 ")
    .replaceAll("**", "")
    // Without the commas: "1,23,456" in Indian grouping confuses some voices.
    .replace(/₹(\d[\d,]*\d|\d)/g, (_, amount: string) => `${amount.replaceAll(",", "")} rupees`);

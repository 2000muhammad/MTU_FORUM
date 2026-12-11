"use client";

import { createContext, useContext } from "react";
import { latinToCyrillic, latinToNewLatin } from "../i18n";

// The card's own language codes: ru, uz, uzn (Özbekça), uzc (Ўзбекча), en.
const CODES = { ru: "ru", uz: "uz", "uz-new": "uzn", "uz-cyrl": "uzc", en: "en" };
const NowLanguage = createContext("ru");

export function NowLanguageProvider({ language, children }) {
  return <NowLanguage.Provider value={CODES[language] || "ru"}>{children}</NowLanguage.Provider>;
}

export const useI18n = () => ({ language: useContext(NowLanguage), t: (key) => key });
export const isUzbek = (language) => language === "uz" || language === "uzn" || language === "uzc";
export const inScript = (language, text) =>
  language === "uzc" ? latinToCyrillic(text) : language === "uzn" ? latinToNewLatin(text) : text;

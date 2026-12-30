import { createElement, Fragment, type ReactNode } from "react";
import text from "../locales/en.json";

export default text;

/** "Up to {price}" → ["Up to ", "price", ""]: the names are at the odd places. */
const splitMessage = (message: string) => message.split(/\{(\w+)\}/);

export const fill = (message: string, values: Record<string, string | number>) =>
  splitMessage(message)
    .map((part, index) => (index % 2 ? values[part] : part))
    .join("");

export const fillNodes = (message: string, values: Record<string, ReactNode>) =>
  splitMessage(message).map((part, index) => createElement(Fragment, { key: index }, index % 2 ? values[part] : part));

export const plural = (
  message: { one: string; other: string },
  count: number,
  values: Record<string, string | number> = {},
) => fill(count === 1 ? message.one : message.other, { count, ...values });

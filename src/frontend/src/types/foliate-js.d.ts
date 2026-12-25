declare module 'foliate-js/view.js';

declare module 'foliate-js/epubcfi.js' {
  export const isCFI: RegExp;
  export function collapse(cfi: string, toEnd?: boolean): string;
  export function compare(a: string, b: string): number;
}

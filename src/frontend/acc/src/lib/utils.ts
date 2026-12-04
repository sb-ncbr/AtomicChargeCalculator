import { type ClassValue, clsx } from "clsx";
import { formatBytes as format } from "molstar/lib/commonjs/mol-util";
import { twMerge } from "tailwind-merge";

export const cn = (...inputs: ClassValue[]): string => {
  return twMerge(clsx(inputs));
};

export const downloadBlob = (data: Blob, filename: string): void => {
  const href = URL.createObjectURL(data);
  const link = document.createElement("a");

  link.href = href;
  link.download = filename;
  document.body.appendChild(link);
  link.click();

  document.body.removeChild(link);
  URL.revokeObjectURL(href);
};

export const formatBytes = (bytes: number): string => {
  if (bytes === 0) {
    return "0";
  }

  return format(bytes);
};

/** Decimals of the charges in the files of a calculation. */
export const CHARGE_DECIMALS = 4;

/**
 * Sum of the charges of a structure, with two decimals.
 *
 * The charges are stored rounded to four decimals, so the sum of many of them is off the
 * total they were calculated with: about 0.006 for 40,000 atoms. A sum that is within
 * that error of a whole number is that number, which is what the method kept.
 */
export const totalCharge = (charges: number[]): number => {
  const sum = charges.reduce((total, charge) => total + charge, 0);
  // Four standard deviations of the sum of the rounding errors, each uniform within
  // half of the last decimal.
  const step = 10 ** -CHARGE_DECIMALS;
  const error = 4 * Math.sqrt(charges.length / 12) * step;
  const whole = Math.round(sum);
  if (Math.abs(sum - whole) <= Math.max(error, 0.005)) {
    return whole;
  }
  return Number(sum.toFixed(2));
};

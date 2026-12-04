import React from 'react';
import {clsx} from 'clsx';
import {twMerge} from 'tailwind-merge';
export const cn=(...args)=>twMerge(clsx(args));
export const Card=({className,...props})=><section className={cn('rounded-xl border border-border bg-card shadow-sm',className)} {...props}/>;
export const Button=({className,variant='default',...props})=><button className={cn('inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2.5 text-sm font-semibold transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary disabled:opacity-50 disabled:cursor-not-allowed',variant==='default'?'bg-primary text-white hover:opacity-90':variant==='outline'?'border border-border bg-card hover:bg-muted':'hover:bg-muted',className)} {...props}/>;
export const Badge=({className,...props})=><span className={cn('inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold whitespace-nowrap',className)} {...props}/>;

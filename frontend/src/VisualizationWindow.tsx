import { useEffect, useMemo, useState } from 'react';
import { X } from 'lucide-react';
import { parsePlotExpression, type PlotDomains, type PlotExpression } from './plotExpression';
import { MathFormula } from './MathText';

const plotBox = { left: 72, top: 20, width: 620, height: 294 };
const defaultExtent = 5;
const number = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 4 });
const tickLabel = (value: number) =>
  Math.abs(value) >= 1e4 || (value !== 0 && Math.abs(value) < 1e-3)
    ? value.toExponential(2)
    : number.format(value);

function sample(expression: PlotExpression, parameters: Record<string, number>, start: number, end: number) {
  return Array.from({ length: 241 }, (_, index) => {
    const x = start + ((end - start) * index) / 240;
    const y = expression.evaluate({ ...parameters, [expression.variable]: x });
    return { x, y };
  });
}

function axisRange(values: number[]): readonly [number, number] {
  const finite = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (!finite.length) return [-1, 1];
  const trim = Math.floor(finite.length * 0.025);
  const low = Math.min(0, finite[trim]),
    high = Math.max(0, finite[finite.length - 1 - trim]);
  const padding = (high - low) * 0.22;
  return padding > 0 && Number.isFinite(padding) ? [low - padding, high + padding] : [-1, 1];
}

function parameterRange(domain: PlotDomains[string] | undefined) {
  if (!domain) return { min: -4, max: 4, step: 0.05, value: 1 };
  const lower = domain.lower?.value ?? domain.upper!.value - 8;
  const upper = domain.upper?.value ?? lower + 8;
  const step = (upper - lower) / 100;
  const min = lower + (domain.lower && !domain.lower.inclusive ? step : 0);
  const max = upper - (domain.upper && !domain.upper.inclusive ? step : 0);
  return { min, max, step, value: (lower + upper) / 2 };
}

function InteractivePlot({ expression, domains }: { expression: PlotExpression; domains: PlotDomains }) {
  const sliders = useMemo(
    () => expression.parameters.map((name) => ({ name, ...parameterRange(domains[name]) })),
    [expression, domains],
  );
  const defaults = useMemo(
    () => Object.fromEntries(sliders.map(({ name, value }) => [name, value])),
    [sliders],
  );
  const [parameters, setParameters] = useState(defaults);
  const [extent, setExtent] = useState(defaultExtent);
  const domain = domains[expression.variable];
  const xRange = (width: number) => {
    const lower = domain?.lower?.value,
      upper = domain?.upper?.value;
    const start = lower ?? (upper === undefined ? -width : upper - width);
    const end =
      upper === undefined ? (lower === undefined ? width : lower + width) : Math.min(start + width, upper);
    const padding = (end - start) * 1e-6;
    return [
      start + (domain?.lower?.inclusive === false ? padding : 0),
      end - (end === upper && domain?.upper?.inclusive === false ? padding : 0),
    ] as const;
  };
  const [start, end] = xRange(extent);
  const [defaultStart, defaultEnd] = xRange(defaultExtent);
  const points = sample(expression, parameters, start, end);
  const [baselineLow, baselineHigh] = axisRange(
    sample(expression, defaults, defaultStart, defaultEnd).map((p) => p.y),
  );
  const bound =
    expression.relation === '='
      ? null
      : expression.relation === '>' || expression.relation === '≥'
        ? 'lower'
        : 'upper';
  const [rangeLow, rangeHigh] = bound ? axisRange(points.map((p) => p.y)) : [baselineLow, baselineHigh];
  const low = Math.min(baselineLow, rangeLow),
    high = Math.max(baselineHigh, rangeHigh);
  const xPixel = (x: number) => plotBox.left + ((x - start) / (end - start)) * plotBox.width;
  const yPixel = (y: number) => plotBox.top + (1 - (y - low) / (high - low)) * plotBox.height;
  const bottom = plotBox.top + plotBox.height;
  const sections: { x: number; y: number }[][] = [];
  let section: (typeof sections)[number] | undefined;
  let previous: number | undefined;
  for (const point of points) {
    if (!Number.isFinite(point.y)) {
      section = undefined;
      previous = undefined;
      continue;
    }
    const jump = previous !== undefined && Math.abs(point.y - previous) > 2 * (high - low);
    if (!section || jump) {
      section = [];
      sections.push(section);
    }
    const y = Math.max(-2000, Math.min(2400, yPixel(point.y)));
    section.push({ x: xPixel(point.x), y });
    previous = point.y;
  }
  const path = sections.map((section) =>
    section.map(({ x, y }, index) => `${index ? 'L' : 'M'}${x.toFixed(2)} ${y.toFixed(2)}`).join(' '),
  );
  const shadingEdge = bound === 'lower' ? plotBox.top : bottom;
  const hasVisible = points.some((point) => Number.isFinite(point.y) && point.y >= low && point.y <= high);
  const ticks = Array.from({ length: 5 }, (_, i) => i / 4);
  const maxExtent =
    domain?.lower && domain?.upper ? Math.min(12, domain.upper.value - domain.lower.value) : 12;
  const rangeLabel = `${expression.variable} range`;
  return (
    <>
      {bound && (
        <p className="plot-bound">
          {bound === 'lower' ? 'Lower' : 'Upper'} bound on {expression.output}. Shading shows values that
          satisfy the inequality.
        </p>
      )}
      <svg
        className="axiom-plot"
        viewBox="0 0 718 365"
        role="img"
        aria-label={`${bound ? `${bound === 'lower' ? 'Lower' : 'Upper'} bound on` : 'Plot of'} ${expression.output} versus ${expression.variable}`}
      >
        <defs>
          <clipPath id="axiom-plot-area">
            <rect {...{ x: plotBox.left, y: plotBox.top, width: plotBox.width, height: plotBox.height }} />
          </clipPath>
        </defs>
        <rect
          className="plot-frame"
          x={plotBox.left}
          y={plotBox.top}
          width={plotBox.width}
          height={plotBox.height}
        />
        {ticks.map((t) => {
          const x = start + t * (end - start),
            y = low + t * (high - low);
          const px = xPixel(x),
            py = yPixel(y);
          return (
            <g key={t} className="plot-ticks">
              <line x1={px} x2={px} y1={plotBox.top} y2={bottom} />
              <line x1={plotBox.left} x2={plotBox.left + plotBox.width} y1={py} y2={py} />
              <text x={px} y={bottom + 19} textAnchor="middle">
                {tickLabel(x)}
              </text>
              <text x={plotBox.left - 10} y={py + 4} textAnchor="end">
                {tickLabel(y)}
              </text>
            </g>
          );
        })}
        <g clipPath="url(#axiom-plot-area)">
          {bound &&
            sections.map((section, index) => (
              <path
                key={index}
                className="plot-bound-region"
                d={`${path[index]} L${section.at(-1)!.x} ${shadingEdge} L${section[0].x} ${shadingEdge} Z`}
              />
            ))}
          <path
            className="plot-curve"
            strokeDasharray={expression.relation === '>' || expression.relation === '<' ? '6 4' : undefined}
            d={path.join(' ')}
          />
        </g>
        <text className="plot-axis" x={plotBox.left + plotBox.width / 2} y={356} textAnchor="middle">
          {expression.variable}
        </text>
        <text
          className="plot-axis"
          x={17}
          y={plotBox.top + plotBox.height / 2}
          textAnchor="middle"
          transform={`rotate(-90 17 ${plotBox.top + plotBox.height / 2})`}
        >
          {expression.output}
        </text>
      </svg>
      {!hasVisible && (
        <p className="plot-message" role="status">
          No finite values are visible in the current plot range. Try a different slider setting.
        </p>
      )}
      <div className="plot-controls">
        {sliders.map(({ name, min, max, step }) => (
          <label key={name} className="plot-slider">
            <span>
              Parameter {name}
              <output>{number.format(parameters[name])}</output>
            </span>
            <input
              type="range"
              aria-label={`Parameter ${name}`}
              min={min}
              max={max}
              step={step}
              value={parameters[name]}
              onChange={(event) => {
                const value = event.currentTarget.valueAsNumber;
                setParameters((previous) => ({ ...previous, [name]: value }));
              }}
            />
          </label>
        ))}
        <label className="plot-slider">
          <span>
            {rangeLabel}
            <output>
              {domain ? `${tickLabel(start)} to ${tickLabel(end)}` : `±${number.format(extent)}`}
            </output>
          </span>
          <input
            type="range"
            aria-label={rangeLabel}
            min={Math.min(0.5, maxExtent / 10)}
            max={maxExtent}
            step={maxExtent < 5 ? 'any' : 0.25}
            value={Math.min(extent, maxExtent)}
            onChange={(event) => setExtent(event.currentTarget.valueAsNumber)}
          />
        </label>
      </div>
    </>
  );
}

type PlotChoice = { formula: string; linkedName?: string; domains: PlotDomains };
export type PlotRequest = { title: string; choices: PlotChoice[] };
export const plotReady = 'axiom-visualization-ready';
export const plotRequest = 'axiom-visualization-request';
export const plotClosed = 'axiom-visualization-closed';

export default function VisualizationWindow() {
  const [request, setRequest] = useState<PlotRequest | null>(null);
  const [waiting, setWaiting] = useState(!!window.opener);
  const [selected, setSelected] = useState(0);
  useEffect(() => {
    document.title = 'Visualize · Axiom';
    document.body.classList.add('axiom-plot-window');
    const opener: Window | null = window.opener;
    if (!opener) return;
    const receive = (event: MessageEvent) => {
      if (
        event.origin !== window.location.origin ||
        event.source !== opener ||
        event.data?.type !== plotRequest
      )
        return;
      const { title, choices } = event.data as PlotRequest;
      if (
        typeof title !== 'string' ||
        !Array.isArray(choices) ||
        choices.length > 32 ||
        choices.some(
          (choice) =>
            typeof choice?.formula !== 'string' ||
            !choice.domains ||
            typeof choice.domains !== 'object' ||
            (choice.linkedName !== undefined && typeof choice.linkedName !== 'string'),
        )
      )
        return;
      setRequest({ title, choices });
      setWaiting(false);
      window.removeEventListener('message', receive);
    };
    window.addEventListener('message', receive);
    opener.postMessage({ type: plotReady }, window.location.origin);
    return () => window.removeEventListener('message', receive);
  }, []);
  const choices = useMemo(
    () =>
      request?.choices.flatMap((choice) => {
        const expression = parsePlotExpression(choice.formula);
        return expression ? [{ ...choice, expression }] : [];
      }) ?? [],
    [request],
  );
  const choice = choices[selected];
  function close() {
    window.opener?.postMessage({ type: plotClosed }, window.location.origin);
    window.opener?.focus();
    window.close();
  }
  return (
    <main
      className="plot-workspace"
      onKeyDown={(event) => {
        if (event.key === 'Escape') close();
      }}
    >
      <header className="plot-heading">
        <h1>{request?.title ?? 'Visualize'}</h1>
        <button className="button" onClick={close}>
          <X size={15} />
          Close
        </button>
      </header>
      {choice ? (
        <>
          {choices.length > 1 && (
            <label className="plot-choice">
              Expression
              <select value={selected} onChange={(event) => setSelected(Number(event.currentTarget.value))}>
                {choices.map(({ expression, linkedName }, index) => (
                  <option key={index} value={index}>
                    {index + 1}. {expression.output} {expression.relation} …
                    {linkedName ? ` · ${linkedName}` : ''}
                  </option>
                ))}
              </select>
            </label>
          )}
          {choice.linkedName && <p className="plot-source">Equation from {choice.linkedName}</p>}
          <div className="plot-formula">
            <MathFormula latex={choice.formula} />
          </div>
          <InteractivePlot key={selected} expression={choice.expression} domains={choice.domains} />
        </>
      ) : (
        <p className="plot-message" role="status">
          {waiting ? (
            'Loading equation…'
          ) : request ? (
            <>
              No supported expression is available on this node or a linked equation. Try a scalar equation
              such as <code>y = a x^2</code>.
            </>
          ) : (
            'Open Visualize from a claim or equation in the paper graph.'
          )}
        </p>
      )}
    </main>
  );
}

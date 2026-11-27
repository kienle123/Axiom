import { useEffect, useRef, useState } from 'react';
import { ChartNoAxesCombined } from 'lucide-react';
import { nodeName } from './graphPresentation';
import { findPlotExpressions } from './plotExpression';
import { plotReady, plotRequest, plotClosed, type PlotRequest } from './VisualizationWindow';
import type { Graph, GraphNode } from './types';

export default function NodeVisualization({ node, graph }: { node: GraphNode; graph: Graph }) {
  const [error, setError] = useState('');
  const active = useRef<{ popup: Window; request: PlotRequest } | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    const closeChild = () => {
      active.current?.popup.close();
      active.current = null;
    };
    const receive = (event: MessageEvent) => {
      const session = active.current;
      if (!session || event.source !== session.popup || event.origin !== window.location.origin) return;
      if (event.data?.type === plotReady) {
        session.popup.postMessage({ type: plotRequest, ...session.request }, window.location.origin);
      } else if (event.data?.type === plotClosed) {
        active.current = null;
        trigger.current?.focus();
      }
    };
    window.addEventListener('message', receive);
    window.addEventListener('pagehide', closeChild);
    const timer = window.setInterval(() => {
      if (active.current?.popup.closed) {
        active.current = null;
        trigger.current?.focus();
      }
    }, 450);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener('message', receive);
      window.removeEventListener('pagehide', closeChild);
      closeChild();
    };
  }, []);

  function open() {
    const url = new URL(window.location.href);
    url.searchParams.set('view', 'visualize');
    const popup = window.open(url, '_blank', 'popup,width=850,height=720');
    if (!popup) {
      setError('The visualization window was blocked. Allow pop-ups for Axiom and try again.');
      return;
    }
    const previous = active.current;
    const choices = findPlotExpressions(node, graph).map(({ expression, domains, equation }) => ({
      formula: expression.formula,
      domains,
      linkedName: equation.id !== node.id ? nodeName(equation, graph) : undefined,
    }));
    active.current = {
      popup,
      request: {
        title: nodeName(node, graph),
        choices,
      },
    };
    previous?.popup.close();
    setError('');
    popup.focus();
  }

  return (
    <>
      <button className="button" ref={trigger} onClick={open}>
        <ChartNoAxesCombined size={14} />
        Visualize
      </button>
      {error && (
        <p className="error-copy plot-open-error" role="alert">
          {error}
        </p>
      )}
    </>
  );
}

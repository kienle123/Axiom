import React from 'react';
import { createRoot } from 'react-dom/client';
import App from './App';
import AuthGate from './components/AuthGate';
import VisualizationWindow from './VisualizationWindow';
import '@xyflow/react/dist/style.css';
import 'katex/dist/katex.min.css';
import './style.css';
import '@fontsource-variable/dm-sans';
import '@fontsource-variable/manrope';

const showVisualization = new URLSearchParams(window.location.search).get('view') === 'visualize';
createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AuthGate>{showVisualization ? <VisualizationWindow /> : <App />}</AuthGate>
  </React.StrictMode>,
);

import React from 'react';
import {createRoot} from 'react-dom/client';
import App from './App';
import '@xyflow/react/dist/style.css';
import 'katex/dist/katex.min.css';
import './style.css';
import '@fontsource-variable/dm-sans';
import '@fontsource-variable/manrope';

createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);

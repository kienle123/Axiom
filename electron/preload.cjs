'use strict';

const { contextBridge } = require('electron');

contextBridge.exposeInMainWorld(
  'axiomDesktop',
  Object.freeze({
    isDesktop: true,
    platform: process.platform,
  }),
);

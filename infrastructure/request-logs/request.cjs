'use strict';

const diagnostics = require('node:diagnostics_channel');
const parent = /^00-([a-f0-9]{32})-([a-f0-9]{16})-0[01]$/;
diagnostics.subscribe('http.server.response.finish', ({request, response}) => {
  try {
    const match = parent.exec(request.headers.traceparent);
    if (!match || !/[1-9a-f]/.test(match[1]) || !/[1-9a-f]/.test(match[2])) return;
    if (process.stdout.writable && !process.stdout.writableNeedDrain) {
      process.stdout.write(`request_complete trace_id=${match[1]} status=${response.statusCode}\n`);
    }
  } catch {
    // A diagnostic subscriber must never throw into the HTTP server.
  }
});

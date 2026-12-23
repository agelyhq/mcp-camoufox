// Preloaded into the browser driver by `driver_stall.py`: stalls the whole driver process
// between the 2 halves of a key press, which is what a loaded machine does at random.
// The press is already in the browser's pipe when the wait begins; the release is not.
'use strict';

const { Socket } = require('node:net');

const { key, times, ms } = JSON.parse(process.env.TEST_DRIVER_STALL);
const write = Socket.prototype.write;
let left = times;

Socket.prototype.write = function (chunk, ...rest) {
  if (left > 0) {
    const text = String(chunk);
    if (text.includes('"Page.dispatchKeyEvent"') && text.includes('"type":"keyup"')
        && text.includes(`"key":${JSON.stringify(key)}`)) {
      left -= 1;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
    }
  }
  return write.call(this, chunk, ...rest);
};

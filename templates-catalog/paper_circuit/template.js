(function () {
  'use strict';
  const {mount, line, group, rect, dot, repeat, bands} = window.ACComposition;
  const renderer = mount(({beat, progress, title, kicker, captions}) => {
    const ink = '#182127', signal = '#ff5319';
    const trace = repeat(4,i => group('translate(0 '+i*24+')',
      line('M0 460H454L604 575H1100',ink,4)+dot(454,460,8,signal)));
    return bands('#e3e4df',ink) + trace + rect(84,143,23,209,signal) +
      title(136,352,206,ink,800,'start',true) + kicker(136,176,ink,640,'start') +
      dot(604+452*progress,575,13,signal) + rect(84,1340,13,50+114*beat,signal) +
      captions({x:132,align:'start',width:785,size:81,sub:'#ced6d8',dx:19,dy:0});
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();

(function () {
  'use strict';
  const {mount, line, rect, wash} = window.ACComposition;
  const renderer = mount(({intro, progress, title, captions}) => {
    const silk='#fff5e6';
    return wash('#13213c',.86)+title(105,214,94,silk,781,'start')+
      line('M108 262h'+(143*intro),silk,3)+
      captions({x:923,align:'end',ink:silk,size:84,sub:'#e7e6fa',dy:7})+
      rect(123,1725,800,2,'#7d859c')+rect(123,1724,800*progress,4,silk);
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();

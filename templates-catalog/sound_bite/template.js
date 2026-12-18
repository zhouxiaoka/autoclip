(function () {
  'use strict';
  const {mount, path, group, rect, wash} = window.ACComposition;
  const renderer = mount(({intro, beat, title, captions}) => {
    const aqua='#8dfce5',night='#100e20';
    const mark=path('M0 0H110V115L46 176H0L43 108H0Z',aqua);
    return wash(night)+rect(0,99,52*intro,117,aqua)+title(89,190,83,'#fff',850,'start')+
      group('translate(896 1197) scale(.52)',mark+group('translate(132 0)',mark))+
      rect(85,1341,9,64+beat*121,aqua)+
      captions({x:124,align:'start',width:785,size:64,ink:'#ffffff',sub:aqua,dx:-17,dy:0});
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();

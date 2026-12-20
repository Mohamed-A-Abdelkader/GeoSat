def test():
    import quality,xlsxwriter
    from shapely.geometry import box,mapping
    import tempfile,core
    from pathlib import Path
    import rasterio as rio,numpy as np
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)
        paths=[]
        for i in (1,2):
            paths.append(p/f'{i}.tif')
            with rio.open(paths[-1],'w',driver='GTiff',crs='EPSG:4326',width=6,height=5,count=1,dtype='uint16',nodata=0,transform=rio.transform.from_origin((i-1)*5,5,1,1)) as ds:ds.write(np.full((5,6),i,dtype='uint16'),1)
        a=box(2,1,9,4)
        assert core.mosaic(paths,a,p,'red',lambda:None)==100
        for n in ('red','red_source'):
            with rio.open(p/(n+'.tif')) as ds:assert ds.read(1).tolist()==[[1,1,1,1,2,2,2]]*3
        assert core.region(mapping(a)).equals(a)
        assert len(core.wanted('a','geo',[]))==9
        assert 'qa_radsat' in core.wanted('l','geo',['qa_radsat'],{'sensor':'l','aux':True})
    # Deterministic fixture inspection for the complete Landsat search-to-file
    # mapping path and the post-1.0.5 Hyperion metadata/product corrections.
    import test_landsat_full_inspection
    assert test_landsat_full_inspection.run()==9
if __name__=='__main__':test();print('PASS')

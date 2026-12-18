# polygonizewithattributes
Polygonize raster file, copying raster attributes to vector attributes

*This is more of a proof-of-concept, for now. It is an update of something I wrote
many years ago (2013, apparently), but I am unsure whether it should be re-factored
or re-designed for modern needs.*

The general idea is that the input is a thematic raster image with a Raster Attribute Table
containing attributes corresponding to each pixel value. The output is a vector file
of the polygons derived from the raster, with the raster attributes copied into the
vector file as vector attributes.


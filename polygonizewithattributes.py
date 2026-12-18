#!/usr/bin/env python
"""
Runs gdal.Polygonize to create a vector file of the given raster,
then copies the raster attributes over as vector attributes.

"""
import os
import argparse
import math

from osgeo import gdal
from osgeo import ogr


__version__ = '0.9.0'


gdal.UseExceptions()


def getCmdargs():
    """
    Get commandline arguments
    """
    p = argparse.ArgumentParser(description="""
        Use GDAL's polygonize, and copy raster attributes to vector""")
    p.add_argument("-r", "--raster", help="Name of input raster file")
    p.add_argument("-v", "--vector", help="Name of output vector file")
    p.add_argument("-f", "--format", default="GPKG",
        help="Name of output vector format (i.e. OGR driver) (default='%(default)s')")
    p.add_argument("-b", "--band", default=1, type=int,
        help="Band number (starting at 1) of raster band to vectorise (default=%(default)s)")
    p.add_argument("-s", "--select", default=None,
        help=("A comma-separated list (no spaces) of attributes " +
              "(column headings) to copy from the raster to the vector. " +
              "The default is to copy all attributes."))
    p.add_argument(
        "-w", "--colwidths", default=None,
        help=("A comma separated list (no spaces) of the widths " +
              "(eg number of characters) for the output attributes. " +
              "The default is to deduce them from the data. " +
              "Must specify the same number of widths as there are " +
              "attributes to be output."))
    p.add_argument("--fidcol", default="FID",
        help="Name of feature ID column (default=%(default)s)")
    p.add_argument(
        "-e", "--eight_connected", action="store_true",
        help="use 8-connectedness, rather than 4, when polgonising")

    args = p.parse_args()
    if args.select:
        args.select = args.select.split(",")
    if args.colwidths:
        args.colwidths = [int(width) for width in args.colwidths.split(",")]

    return args


def main():
    """
    Main routine
    """
    cmdargs = getCmdargs()

    (colHeadings, colUsage, rowList) = readRAT(cmdargs.raster, layerNum=cmdargs.band)

    # Select particular attributes if required.
    if cmdargs.select:
        colIdxs = [idx for idx in range(len(colHeadings)) if colHeadings[idx] in cmdargs.select]
        colHeadings = [colHeadings[idx] for idx in colIdxs]
        srowList = []
        for row in rowList:
            srowList.append([row[idx] for idx in colIdxs])
        rowList = srowList
        # Print warning if column in cmdargs.select not in colHeadings.
        missing = [ch for ch in cmdargs.select if ch not in colHeadings]
        if len(missing) > 0:
            msg = ("Cannot find these selected attributes in " +
                   "{}:\n{}".format(cmdargs.raster, "\n".join(missing)))
            print(msg)

    srs = getSpatialRef(cmdargs.raster)
    (outDs, lyr) = openLayer(cmdargs, colHeadings, colUsage, cmdargs.colwidths, rowList, srs)
    polygonise(cmdargs, lyr)
    copyAttributes(cmdargs, outDs, lyr, colHeadings, colUsage, rowList)


def openLayer(cmdargs, colHeadings, colUsage, colWidths, rowList, srs):
    """
    Create a new layer for the output, with all the attributes from the
    raster attribute table.
    """
    drvr = ogr.GetDriverByName(cmdargs.format)
    if os.path.exists(cmdargs.vector):
        drvr.DeleteDataSource(cmdargs.vector)

    outDs = drvr.CreateDataSource(cmdargs.vector)

    sfx = os.path.splitext(cmdargs.vector)[1]
    lyrName = cmdargs.vector.replace(sfx, '')
    lyr = outDs.CreateLayer(lyrName, srs=srs, geom_type=ogr.wkbPolygon)

    # Create all fields
    fieldDef = ogr.FieldDefn(cmdargs.fidcol, ogr.OFTInteger)
    width = int(math.ceil(math.log10(len(rowList))) + 1)
    fieldDef.SetWidth(width)
    lyr.CreateField(fieldDef)

    numFields = len(colHeadings)
    for i in range(numFields):
        if colUsage[i] == gdal.GFU_Generic:
            fieldName = colHeadings[i]
            dtype = type(rowList[0][i])
            if dtype == int:
                fieldType = ogr.OFTInteger
            elif dtype == float:
                fieldType = ogr.OFTReal
            elif dtype == str:
                fieldType = ogr.OFTString
            else:
                fieldType = None

            # Grab the entire column
            column = [rowList[j][i] for j in range(len(rowList))]

            fieldDef = ogr.FieldDefn(fieldName, fieldType)
            # Work out the width if not supplied
            if colWidths:
                width = colWidths[i]
            else:
                if fieldType == ogr.OFTString:
                    width = max([len(v) for v in column])
                elif fieldType == ogr.OFTInteger:
                    maxVal = max(column)
                    width = int(math.ceil(math.log10(maxVal)) + 1)
                elif fieldType == ogr.OFTReal:
                    maxVal = max(column)
                    width = 10
                    if maxVal == 0:
                        maxVal = 1
                    integerWidth = int(math.ceil(math.log10(maxVal)) + 1)
                    width = max(width, integerWidth)
            fieldDef.SetWidth(width)

            # Set the precision
            if fieldType == ogr.OFTReal:
                maxVal = max(column)
                width = 10
                if maxVal == 0:
                    maxVal = 1
                integerWidth = int(math.ceil(math.log10(maxVal)) + 1)
                width = max(width, integerWidth)
                precision = max((width - integerWidth - 1), 0)
                fieldDef.SetPrecision(precision)

            lyr.CreateField(fieldDef)

    return (outDs, lyr)


def polygonise(cmdargs, lyr):
    """
    Run gdal.Polygonize to create the vector file, with no attributes.
    """
    inDs = gdal.Open(cmdargs.raster)
    band = inDs.GetRasterBand(cmdargs.band)
    fidColumn = 0
    maskband = band.GetMaskBand()
    options = []
    if cmdargs.eight_connected:
        # See the GDALPolygonize function documentation:
        # http://www.gdal.org/gdal__alg_8h.html
        options.append("8CONNECTED=8")
    gdal.Polygonize(band, maskband, lyr, fidColumn, options=options)


def copyAttributes(cmdargs, outDs, lyr, colHeadings, colUsage, rowList):
    """
    Copy over the attributes from the raster
    """
    outDs.SyncToDisk()
    lyr.ResetReading()

    # First make a dictionary of the raster attribute table
    attrDict = {}
    numRows = len(rowList)
    for i in range(numRows):
        attrDict[i] = rowList[i]

    numAttr = len(colHeadings)

    # Now loop through all features, and add the attributes for that fid
    feat = lyr.GetNextFeature()
    while feat is not None:
        fid = feat.GetField(cmdargs.fidcol)
        row = attrDict[fid]
        for i in range(numAttr):
            if colUsage[i] == gdal.GFU_Generic:
                feat.SetField(colHeadings[i], row[i])
        lyr.SetFeature(feat)

        feat = lyr.GetNextFeature()

    outDs.SyncToDisk()


def getSpatialRef(rasterfile):
    """
    Return the spatial reference object
    """
    ds = gdal.Open(rasterfile)
    srs = ds.GetSpatialRef()
    return srs


def readRAT(infile, layerNum=1):
    """
    Read the Raster Attribute Table from the given file.
    Returns a tuple (colHeadings, rowList).
    rowList is a list of rows, with list index equal to row index in table.
    Each row is a list of column entries. Datatypes of entries are preserved.
    colHeadings is a list of strings.

    The infile can be given as either a filename string, an open GDAL dataset,
    or an open GDAL raster band. If infile is a filename or a dataset,
    then layerNum is used to select which band.
    """
    ds = gdal.Open(infile)
    band = ds.GetRasterBand(layerNum)
    attrTbl = band.GetDefaultRAT()
    numCols = attrTbl.GetColumnCount()

    colHeadings = []
    colType = []
    colUsage = []
    for j in range(numCols):
        heading = attrTbl.GetNameOfCol(j)
        colHeadings.append(heading)
        colType.append(attrTbl.GetTypeOfCol(j))
        colUsage.append(attrTbl.GetUsageOfCol(j))

    rowList = []
    numRows = attrTbl.GetRowCount()
    for i in range(numRows):
        row = []
        for j in range(numCols):
            if colType[j] == gdal.GFT_Integer:
                val = attrTbl.GetValueAsInt(i, j)
            elif colType[j] == gdal.GFT_Real:
                val = attrTbl.GetValueAsDouble(i, j)
            elif colType[j] == gdal.GFT_String:
                val = attrTbl.GetValueAsString(i, j)
            row.append(val)
        rowList.append(row)
    return (colHeadings, colUsage, rowList)


if __name__ == "__main__":
    main()

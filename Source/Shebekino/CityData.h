#pragma once
#include "CoreMinimal.h"
#include "Dom/JsonObject.h"

namespace CityData
{
using FObject = TSharedPtr<FJsonObject>;
FString Root();
FObject Json(const FString& Name);
bool Bytes(const FString& Name, TArray<uint8>& Out);
FVector2D Pair(const FObject& Obj, const TCHAR* Key);
}

struct FCityStop
{
    FString Name, Address, Id;
    FVector Feet;
    float Yaw = 0;
};

struct FCityDoor
{
    FString Name;
    FVector From, To;
    float Yaw = 0;
    float Range = 410;
};

class FCityWalk
{
public:
    bool Load();
    bool Ground(const FVector2D& PositionCM, float& HeightCM) const;
    bool IsClear(const FVector2D& PositionCM) const;
    TArray<FCityStop> Stops;
    TArray<FCityDoor> Doors;
private:
    struct FTile { int32 X, Y; double Step; int32 N, Offset; };
    struct FFootprint
    {
        FVector2D Center, Half, LocalHalf;
        double Cos = 1, Sin = 0;
        TArray<FVector2D> Outline;
        bool Contains(const FVector2D& P) const;
    };
    TArray<uint8> Samples;
    TMap<FIntPoint, FTile> Tiles;
    TArray<FFootprint> Footprints;
    TMap<FIntPoint, TArray<int32>> Blocks;
};

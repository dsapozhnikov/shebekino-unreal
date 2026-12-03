#include "CityData.h"
#include "Misc/FileHelper.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"

namespace CityData
{
FString Root() { return FPaths::ProjectContentDir() / TEXT("Route/City"); }
FObject Json(const FString& Name)
{
    FString Data;
    FObject Out;
    if (!FFileHelper::LoadFileToString(Data, *(Root() / Name)) ||
        !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Data), Out))
        UE_LOG(LogTemp, Error, TEXT("City JSON could not be read: %s"), *Name);
    return Out;
}
bool Bytes(const FString& Name, TArray<uint8>& Out)
{
    return FFileHelper::LoadFileToArray(Out, *(Root() / Name));
}
FVector2D Pair(const FObject& Obj, const TCHAR* Key)
{
    const auto& A = Obj->GetArrayField(Key);
    return {A[0]->AsNumber(), A[1]->AsNumber()};
}
}

namespace
{
using namespace CityData;
FVector Feet(const FObject& P)
{
    return FVector(P->GetNumberField(TEXT("x")), P->GetNumberField(TEXT("z")), P->GetNumberField(TEXT("y"))) * 100.;
}
double OptionalNumber(const FObject& Obj, const TCHAR* Field, double Fallback = 0.)
{
    double V;
    return Obj->TryGetNumberField(Field,V) ? V : Fallback;
}
// The original camera at yaw 0 looks toward negative Three Z.
float Facing(double Angle) { return FMath::RadiansToDegrees(-Angle) - 90.f; }
}

bool FCityWalk::Load()
{
    using namespace CityData;
    const auto Nav = Json(TEXT("navigation.json"));
    const auto Grid = Json(TEXT("navigation-grid.json"));
    if (!Nav || !Grid || !Bytes(Grid->GetStringField(TEXT("file")), Samples)) return false;
    for (const auto& Value : Grid->GetArrayField(TEXT("tiles")))
    {
        auto O = Value->AsObject();
        FTile T{int32(O->GetNumberField(TEXT("x"))), int32(O->GetNumberField(TEXT("z"))),
            O->GetNumberField(TEXT("step")), int32(O->GetNumberField(TEXT("resolution"))), int32(O->GetNumberField(TEXT("offset")))};
        if (T.Step <= 0 || T.N < 2 || T.Offset < 0 || int64(T.Offset)+int64(T.N)*T.N*2 > Samples.Num()) return false;
        Tiles.Add(FIntPoint(T.X/48,T.Y/48),T);
    }
    for (const auto& Value : Nav->GetArrayField(TEXT("stops")))
    {
        auto O = Value->AsObject(); FCityStop S;
        S.Name=O->GetStringField(TEXT("name")); O->TryGetStringField(TEXT("address"),S.Address);
        O->TryGetStringField(TEXT("id"),S.Id);
        S.Feet=Feet(O); S.Yaw=Facing(OptionalNumber(O,TEXT("yaw")));
        Stops.Add(MoveTemp(S));
    }
    for (const auto& Value : Nav->GetArrayField(TEXT("solids")))
    {
        auto O=Value->AsObject(); FFootprint F;
        F.Center={O->GetNumberField(TEXT("x")),O->GetNumberField(TEXT("z"))};
        F.Half={O->GetNumberField(TEXT("w")),O->GetNumberField(TEXT("d"))};
        F.LocalHalf={OptionalNumber(O,TEXT("localWidth"),F.Half.X),OptionalNumber(O,TEXT("localDepth"),F.Half.Y)};
        F.Cos=OptionalNumber(O,TEXT("plotCos"),1); F.Sin=OptionalNumber(O,TEXT("plotSin"));
        const TArray<TSharedPtr<FJsonValue>>* Ring;
        if (O->TryGetArrayField(TEXT("outline"),Ring))
            for (const auto& P:*Ring) { const auto& A=P->AsArray(); F.Outline.Emplace(A[0]->AsNumber(),A[1]->AsNumber()); }
        const int32 Id=Footprints.Add(F);
        for (int32 X=FMath::FloorToInt((F.Center.X-F.Half.X-.3)/8); X<=FMath::FloorToInt((F.Center.X+F.Half.X+.3)/8); ++X)
            for(int32 Y=FMath::FloorToInt((F.Center.Y-F.Half.Y-.3)/8);Y<=FMath::FloorToInt((F.Center.Y+F.Half.Y+.3)/8);++Y)
                Blocks.FindOrAdd(FIntPoint(X,Y)).Add(Id);
    }
    for (const auto& KV : Nav->GetObjectField(TEXT("buildings"))->Values)
    {
        auto Room=KV.Value->AsObject();
        for (bool bExit : {false,true})
        {
            auto From=Room->GetObjectField(bExit?TEXT("inner"):TEXT("outer"));
            auto To=Room->GetObjectField(bExit?TEXT("outer"):TEXT("inner"));
            const double A=OptionalNumber(To,TEXT("angle"));
            const bool Service=KV.Key==TEXT("service");
            const double D=(bExit?1.:-1.)*(Service?(bExit?365.:168.):bExit?230.:KV.Key==TEXT("office")?480.:450.);
            Doors.Add({bExit?TEXT("Выйти на улицу"):Room->GetStringField(TEXT("enter")),Feet(From),
                Feet(To)+FVector(FMath::Sin(A)*D,FMath::Cos(A)*D,0),Facing(A+(bExit?PI:0)),Service&&bExit?145.f:420.f});
        }
    }
    auto AddPortal=[this](const CityData::FObject& Room,const FString& Title)
    {
        for(bool bExit:{false,true})
        {
            const auto From=Room->GetObjectField(bExit?TEXT("inner"):TEXT("outer"));
            const auto To=Room->GetObjectField(Room->HasField(bExit?TEXT("exitAt"):TEXT("enterAt"))?
                (bExit?TEXT("exitAt"):TEXT("enterAt")):(bExit?TEXT("outer"):TEXT("inner")));
            Doors.Add({bExit?TEXT("Выйти на улицу"):Title,Feet(From),Feet(To),
                Facing(OptionalNumber(To,TEXT("yaw"),OptionalNumber(Room,TEXT("angle")))+(bExit&&!Room->HasField(TEXT("exitAt"))?PI:0)),220.f});
        }
    };
    for(const auto& KV:Nav->GetObjectField(TEXT("stationDoors"))->Values) AddPortal(KV.Value->AsObject(),TEXT("Войти в зал ожидания"));
    AddPortal(Nav->GetObjectField(TEXT("grocer")),TEXT("Войти в магазин"));
    if(Nav->HasField(TEXT("cafeDoors")))
    {
        const auto Cafe=Nav->GetObjectField(TEXT("cafeDoors"));
        if(Cafe->HasField(TEXT("outer"))) AddPortal(Cafe,TEXT("Войти в кафе"));
        else for(const auto& KV:Cafe->Values) AddPortal(KV.Value->AsObject(),TEXT("Войти в кафе"));
    }
    return !Stops.IsEmpty() && !Tiles.IsEmpty();
}

bool FCityWalk::FFootprint::Contains(const FVector2D& P) const
{
    constexpr double Radius=.25;
    const FVector2D D=P-Center;
    if(FMath::Abs(D.X)>Half.X+Radius || FMath::Abs(D.Y)>Half.Y+Radius) return false;
    if(Outline.Num()<3)
        return FMath::Abs(D.X*Cos-D.Y*Sin)<LocalHalf.X+Radius && FMath::Abs(D.X*Sin+D.Y*Cos)<LocalHalf.Y+Radius;
    bool Inside=false;
    for(int32 I=0,J=Outline.Num()-1;I<Outline.Num();J=I++)
    {
        const FVector2D A=Outline[J],B=Outline[I],E=B-A;
        const double T=FMath::Clamp(FVector2D::DotProduct(P-A,E)/FMath::Max(E.SizeSquared(),1.e-12),0.,1.);
        if((P-A-E*T).SizeSquared()<Radius*Radius) return true;
        if((A.Y>P.Y)!=(B.Y>P.Y) && P.X<(B.X-A.X)*(P.Y-A.Y)/(B.Y-A.Y)+A.X) Inside=!Inside;
    }
    return Inside;
}
bool FCityWalk::IsClear(const FVector2D& CM) const
{
    const FVector2D P=CM/100.;
    const auto* B=Blocks.Find(FIntPoint(FMath::FloorToInt32(P.X/8),FMath::FloorToInt32(P.Y/8)));
    if(B) for(int32 Id:*B) if(Footprints[Id].Contains(P)) return false;
    return true;
}
bool FCityWalk::Ground(const FVector2D& CM,float& HeightCM) const
{
    const FVector2D M=CM/100.;
    const auto* T=Tiles.Find(FIntPoint(FMath::FloorToInt32(M.X/48),FMath::FloorToInt32(M.Y/48)));
    if(!T) return false;
    const double U=(M.X-T->X)/T->Step,V=(M.Y-T->Y)/T->Step;
    const int32 I=FMath::Clamp(FMath::FloorToInt(U),0,T->N-2),J=FMath::Clamp(FMath::FloorToInt(V),0,T->N-2);
    auto Sample=[&](int32 X,int32 Y){int16 S; FMemory::Memcpy(&S,Samples.GetData()+T->Offset+2*(X+Y*T->N),2);return S;};
    if(Sample(FMath::RoundToInt(U),FMath::RoundToInt(V))==MIN_int16) return false;
    float Sum=0,Weight=0;
    for(int32 Y=0;Y<2;++Y) for(int32 X=0;X<2;++X)
    {
        const int16 S=Sample(I+X,J+Y);
        if(S==MIN_int16) continue;
        const float W=(X?U-I:1-U+I)*(Y?V-J:1-V+J);
        Sum+=S*W; Weight+=W;
    }
    if(Weight<=0) return false;
    HeightCM=Sum/Weight; return true;
}

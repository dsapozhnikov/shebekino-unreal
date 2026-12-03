#include "CityView.h"
#include "CityData.h"
#include "Components/InstancedStaticMeshComponent.h"
#include "Engine/StaticMesh.h"
#include "Engine/Texture2D.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "MeshDescription.h"
#include "MeshDescriptionBuilder.h"
#include "StaticMeshAttributes.h"
#include "ProceduralMeshComponent.h"
#include "Misc/Paths.h"

namespace
{
struct FCityVertex
{
    float X,Y,Z;
    int8 NX,NY,NZ,Pad;
    float U,V;
    uint8 R,G,B,A;
    FVector Pos() const { return {X,Y,Z}; }
    FVector Normal() const { return FVector(NX,NY,NZ).GetSafeNormal(); }
    FLinearColor Tint() const { return FLinearColor::FromSRGBColor(FColor(R,G,B,A)); }
};
struct FCityInstance
{
    uint32 Geometry, Material;
    float M[12];
    uint8 R,G,B,A;
    FMatrix Matrix() const
    {
        return FMatrix(FPlane(M[0],M[4],M[8],0),FPlane(M[1],M[5],M[9],0),
            FPlane(M[2],M[6],M[10],0),FPlane(M[3],M[7],M[11],1));
    }
};
static_assert(sizeof(FCityVertex)==28 && sizeof(FCityInstance)==60);
struct FGeo
{
    int32 File=0,Offset=0,NV=0,NI=0,Uses=0,Lod=INDEX_NONE;
    float Radius=0;
    UStaticMesh* Prototype=nullptr;
};
struct FStyle
{
    int32 Page=0,Blend=0,Side=0;
    FVector2D Repeat,Offset,Origin,Extent;
    bool WrapU=false,WrapV=false,Water=false;
    FLinearColor Color;
};
struct FCell
{
    FString File;
    FVector2D Min,Max;
    TArray<UPrimitiveComponent*> Components;
    int8 Level=-1;
    double Distance(const FVector2D& Eye) const
    {
        const double X=FMath::Max3(Min.X-Eye.X,0.,Eye.X-Max.X);
        const double Y=FMath::Max3(Min.Y-Eye.Y,0.,Eye.Y-Max.Y);
        return FMath::Sqrt(X*X+Y*Y);
    }
};
struct FInstances
{
    TArray<FTransform> Transforms;
    TArray<float> Attributes;
};
const TCHAR* MaterialNames[]={TEXT("CitySurface"),TEXT("CityCutout"),TEXT("CityTranslucent"),
    TEXT("CityInstancedSurface"),TEXT("CityInstancedCutout"),TEXT("CityInstancedTranslucent")};
}
struct FCityRenderState
{
    TArray<TArray<uint8>> Files;
    TArray<FGeo> Geometry;
    TArray<FStyle> Styles;
    TArray<UMaterialInterface*> Materials;
    int32 WaterSlot=INDEX_NONE;
    TArray<FCell> Cells;
    FVector2D LastEye=FVector2D(1.e20,1.e20);
    TArray<TPair<int32,bool>> Queue;
    int32 Active=0;
};

ACityView::ACityView()
{
    Anchor=CreateDefaultSubobject<USceneComponent>(TEXT("CityRoot"));
    Anchor->SetMobility(EComponentMobility::Static);
    SetRootComponent(Anchor);
}
ACityView::~ACityView() = default;
bool ACityView::Open()
{
    using namespace CityData;
    const auto Manifest=Json(TEXT("city.json"));
    if(!Manifest || Manifest->GetIntegerField(TEXT("version"))!=1) return false;
    Data=MakeShared<FCityRenderState>();
    for(const auto& Atlas:Manifest->GetArrayField(TEXT("atlases")))
    {
        const FString Name=FPaths::GetBaseFilename(Atlas->AsString());
        auto* Tex=LoadObject<UTexture2D>(nullptr,*(TEXT("/Game/CityTextures/")+Name+TEXT(".")+Name));
        if(!Tex) return false;
        for(const TCHAR* M:MaterialNames)
        {
            auto* Base=LoadObject<UMaterialInterface>(nullptr,*FString::Printf(TEXT("/Game/Materials/%s.%s"),M,M));
            if(!Base) return false;
            auto* MI=UMaterialInstanceDynamic::Create(Base,this);
            MI->SetTextureParameterValue(TEXT("CityAtlas"),Tex);
            Assets.Add(MI); Data->Materials.Add(MI);
        }
    }
    if(auto* Water=LoadObject<UMaterialInterface>(nullptr,TEXT("/Game/Materials/CityWater.CityWater")))
    {
        Assets.Add(Water); Data->WaterSlot=Data->Materials.Add(Water);
    }
    for(const auto& Entry:Manifest->GetArrayField(TEXT("materials")))
    {
        const auto O=Entry->AsObject(); FStyle S;
        S.Page=O->GetIntegerField(TEXT("page")); S.Side=O->GetIntegerField(TEXT("side"));
        const FString Blend=O->GetStringField(TEXT("blend"));
        O->TryGetBoolField(TEXT("water"),S.Water);
        S.Blend=Blend==TEXT("translucent")?2:(Blend==TEXT("masked") || S.Side==2)?1:0;
        const auto& Rect=O->GetArrayField(TEXT("rect"));
        S.Origin={Rect[0]->AsNumber(),Rect[1]->AsNumber()}; S.Extent={Rect[2]->AsNumber(),Rect[3]->AsNumber()};
        S.Repeat=Pair(O,TEXT("repeat")); S.Offset=Pair(O,TEXT("offset"));
        if(O->GetBoolField(TEXT("flipY"))) { S.Repeat.Y*=-1; S.Offset.Y=1-S.Offset.Y; }
        const auto& Wrap=O->GetArrayField(TEXT("wrap")); S.WrapU=Wrap[0]->AsBool(); S.WrapV=Wrap[1]->AsBool();
        const auto& C=O->GetArrayField(TEXT("color"));
        S.Color=FLinearColor::FromSRGBColor(FColor(C[0]->AsNumber(),C[1]->AsNumber(),C[2]->AsNumber(),C[3]->AsNumber()));
        if(!Data->Materials.IsValidIndex(S.Page*6+5)) return false;
        Data->Styles.Add(S);
    }
    TMap<FString,int32> Files;
    for(const auto& Entry:Manifest->GetArrayField(TEXT("geometries")))
    {
        auto O=Entry->AsObject(); FGeo G;
        const FString File=O->GetStringField(TEXT("file"));
        if(!Files.Contains(File))
        {
            TArray<uint8> B; if(!Bytes(File,B)) return false;
            Files.Add(File,Data->Files.Add(MoveTemp(B)));
        }
        G.File=Files[File]; G.Offset=O->GetIntegerField(TEXT("offset"));
        G.NV=O->GetIntegerField(TEXT("vertices")); G.NI=O->GetIntegerField(TEXT("indices"));
        G.Uses=O->GetIntegerField(TEXT("uses")); G.Radius=O->GetNumberField(TEXT("boundsRadius"));
        O->TryGetNumberField(TEXT("lod"),G.Lod);
        if(G.Offset<0 || G.NV<0 || G.NI<0 || G.NI%3 || G.Offset%4 ||
           int64(G.Offset)+int64(G.NV)*28+int64(G.NI)*4>Data->Files[G.File].Num()) return false;
        Data->Geometry.Add(G);
    }
    for(const auto& Entry:Manifest->GetArrayField(TEXT("cells")))
    {
        auto O=Entry->AsObject(); FCell C; C.File=O->GetStringField(TEXT("file"));
        const auto& B=O->GetArrayField(TEXT("bounds"));
        C.Min={B[0]->AsNumber(),B[1]->AsNumber()}; C.Max={B[2]->AsNumber(),B[3]->AsNumber()};
        Data->Cells.Add(MoveTemp(C));
    }
    UE_LOG(LogTemp,Display,TEXT("Shebekino city: %d cells, %d mesh prototypes, %d materials"),Data->Cells.Num(),Data->Geometry.Num(),Data->Styles.Num());
    return true;
}

UStaticMesh* ACityView::BuildPrototype(int32 Id)
{
    auto& G=Data->Geometry[Id];
    if(G.Prototype) return G.Prototype;
    const auto* V=reinterpret_cast<const FCityVertex*>(Data->Files[G.File].GetData()+G.Offset);
    const auto* Idx=reinterpret_cast<const uint32*>(V+G.NV);
    FMeshDescription Mesh;
    FStaticMeshAttributes Attributes(Mesh); Attributes.Register();
    FMeshDescriptionBuilder B; B.SetMeshDescription(&Mesh); B.SetNumUVLayers(1); B.ReserveNewVertices(G.NV);
    const FPolygonGroupID Group=B.AppendPolygonGroup(TEXT("City"));
    TArray<FVertexID> Positions; Positions.Reserve(G.NV);
    for(int32 I=0;I<G.NV;++I) Positions.Add(B.AppendVertex(V[I].Pos()));
    for(int32 I=0;I<G.NI;I+=3)
    {
        FVertexInstanceID Corner[3];
        for(int32 K=0;K<3;++K)
        {
            const uint32 J=Idx[I+K]; if(J>=uint32(G.NV)) return nullptr;
            const auto& P=V[J];
            Corner[K]=B.AppendInstance(Positions[J]);
            const FVector Normal=P.Normal(); FVector Tangent,Other; Normal.FindBestAxisVectors(Tangent,Other);
            B.SetInstanceTangentSpace(Corner[K],Normal,Tangent,1);
            B.SetInstanceUV(Corner[K],{P.U,P.V});
            const auto C=P.Tint();
            B.SetInstanceColor(Corner[K],FVector4f(C.R,C.G,C.B,C.A));
        }
        B.AppendTriangle(Corner[0],Corner[1],Corner[2],Group);
    }
    auto* SM=NewObject<UStaticMesh>(this);
    SM->GetStaticMaterials().Emplace(Data->Materials[3],TEXT("City"));
    UStaticMesh::FBuildMeshDescriptionsParams Params;
    Params.bFastBuild=true; Params.bMarkPackageDirty=false; Params.bCommitMeshDescription=false;
    if(!SM->BuildFromMeshDescriptions({&Mesh},Params)) return nullptr;
    Assets.Add(SM); G.Prototype=SM;
    return SM;
}

void ACityView::LoadCell(int32 Id,bool Far)
{
    auto& Cell=Data->Cells[Id];
    if(Cell.Level!=-1) UnloadCell(Id);
    TArray<uint8> Raw;
    if(!CityData::Bytes(Cell.File,Raw) || Raw.Num()%sizeof(FCityInstance)) { UE_LOG(LogTemp,Error,TEXT("Unreadable city cell %s"),*Cell.File); return; }
    TMap<int32,FProcMeshSection> Baked;
    TMap<FIntPoint,FInstances> Repeated;
    const auto* Items=reinterpret_cast<const FCityInstance*>(Raw.GetData());
    for(int32 I=0;I<int32(Raw.Num()/sizeof(FCityInstance));++I)
    {
        const auto& It=Items[I]; if(!Data->Geometry.IsValidIndex(It.Geometry)||!Data->Styles.IsValidIndex(It.Material)) continue;
        const auto& Full=Data->Geometry[It.Geometry]; const auto& S=Data->Styles[It.Material];
        const auto M=It.Matrix(); const double Det=M.Determinant();
        const double Scale=M.GetScaleVector().GetMax();
        const bool UseLod=Data->Geometry.IsValidIndex(Full.Lod) && (Far || Full.Radius*Scale<.48 ||
            FVector2D::Distance(FVector2D(M.GetOrigin().X,M.GetOrigin().Y)*.01,Data->LastEye)>38);
        const int32 RenderId=UseLod?Full.Lod:int32(It.Geometry);
        const auto& G=Data->Geometry[RenderId];
        if(FMath::Abs(Det)<1.e-12 || !G.NV || !G.NI) continue;
        if(Far && Full.Radius*Scale<.70) continue;
        const FLinearColor Tint=S.Color*FLinearColor::FromSRGBColor(FColor(It.R,It.G,It.B,It.A));
        const bool Water=S.Water && Data->WaterSlot!=INDEX_NONE;
        const int32 Slot=Water?Data->WaterSlot:S.Page*6+S.Blend;
        if(!Water && Full.Uses>=30 && G.NV<=1500 && Det>0 && S.Side!=1 && BuildPrototype(RenderId))
        {
            auto& Bucket=Repeated.FindOrAdd(FIntPoint(RenderId,Slot+3));
            Bucket.Transforms.Emplace(M);
            const float Custom[]={Tint.R,Tint.G,Tint.B,Tint.A,float(S.Repeat.X),float(S.Repeat.Y),float(S.Offset.X),float(S.Offset.Y),
                float(S.Origin.X),float(S.Origin.Y),float(S.Extent.X),float(S.Extent.Y),float(S.WrapU),float(S.WrapV)};
            Bucket.Attributes.Append(Custom,UE_ARRAY_COUNT(Custom));
            continue;
        }
        const auto* V=reinterpret_cast<const FCityVertex*>(Data->Files[G.File].GetData()+G.Offset);
        const auto* Idx=reinterpret_cast<const uint32*>(V+G.NV);
        auto& Section=Baked.FindOrAdd(Slot);
        const int32 Start=Section.ProcVertexBuffer.Num();
        Section.ProcVertexBuffer.AddDefaulted(G.NV);
        const FMatrix Normals=M.InverseFast().GetTransposed();
        for(int32 J=0;J<G.NV;++J)
        {
            auto& D=Section.ProcVertexBuffer[Start+J];
            D.Position=M.TransformPosition(V[J].Pos()); Section.SectionLocalBox+=D.Position;
            D.Normal=FVector(Normals.TransformVector(V[J].Normal())).GetSafeNormal()*(S.Side==1?-1.:1.);
            FVector T,B; D.Normal.FindBestAxisVectors(T,B); D.Tangent=FProcMeshTangent(T,false);
            D.Color=(Tint*V[J].Tint()).ToFColor(false);
            D.UV0={V[J].U*S.Repeat.X+S.Offset.X,V[J].V*S.Repeat.Y+S.Offset.Y};
            if(!S.WrapU) D.UV0.X=FMath::Clamp(D.UV0.X,0.,.99999);
            if(!S.WrapV) D.UV0.Y=FMath::Clamp(D.UV0.Y,0.,.99999);
            D.UV1=S.Origin; D.UV2=S.Extent;
        }
        const bool Reverse=(Det<0)!=(S.Side==1);
        for(int32 J=0;J<G.NI;J+=3)
        {
            Section.ProcIndexBuffer.Add(Start+Idx[J]);
            Section.ProcIndexBuffer.Add(Start+Idx[J+(Reverse?2:1)]);
            Section.ProcIndexBuffer.Add(Start+Idx[J+(Reverse?1:2)]);
        }
    }
    auto Setup=[this,&Cell](UPrimitiveComponent* C)
    {
        C->SetMobility(EComponentMobility::Static); C->SetupAttachment(Anchor);
        C->SetCollisionEnabled(ECollisionEnabled::NoCollision); C->SetCanEverAffectNavigation(false);
        AddInstanceComponent(C); Cell.Components.Add(C);
    };
    if(Baked.Num())
    {
        auto* C=NewObject<UProceduralMeshComponent>(this); Setup(C); int32 Index=0;
        for(auto& KV:Baked) { C->SetProcMeshSection(Index,KV.Value); C->SetMaterial(Index++,Data->Materials[KV.Key]); }
        C->RegisterComponent();
    }
    for(auto& KV:Repeated)
    {
        auto* C=NewObject<UInstancedStaticMeshComponent>(this); Setup(C);
        C->SetStaticMesh(Data->Geometry[KV.Key.X].Prototype); C->SetMaterial(0,Data->Materials[KV.Key.Y]);
        C->SetNumCustomDataFloats(14);
        C->AddInstances(KV.Value.Transforms,false,false,false);
        C->SetCustomData(0,KV.Value.Transforms.Num()-1,KV.Value.Attributes,false);
        C->RegisterComponent();
    }
    Cell.Level=Far?1:0; ++Data->Active;
}
void ACityView::UnloadCell(int32 Id)
{
    auto& Cell=Data->Cells[Id];
    for(auto* C:Cell.Components) { RemoveInstanceComponent(C); C->DestroyComponent(); }
    Cell.Components.Reset(); Cell.Level=-1; --Data->Active;
}
void ACityView::Stream(const FVector& Location,bool Arrived)
{
    if(!Data) return;
    const FVector2D Eye(Location.X/100,Location.Y/100);
    if(Arrived || (Eye-Data->LastEye).SizeSquared()>36)
    {
        Data->Queue.Reset(); Data->LastEye=Eye;
        for(int32 I=0;I<Data->Cells.Num();++I)
        {
            auto& C=Data->Cells[I]; const double D=C.Distance(Eye);
            if(D>175) { if(C.Level!=-1) UnloadCell(I); continue; }
            const bool Far=D>(C.Level==0?83.:70.);
            if(D<=155 && C.Level!=int8(Far)) Data->Queue.Emplace(I,Far);
        }
        Data->Queue.Sort([&](const auto& A,const auto& B){
            return Data->Cells[A.Key].Distance(Eye)>Data->Cells[B.Key].Distance(Eye); });
    }
    const double End=FPlatformTime::Seconds()+(Arrived?.030:.006);
    while(Data->Queue.Num())
    {
        const auto Next=Data->Queue.Pop(EAllowShrinking::No); LoadCell(Next.Key,Next.Value);
        if(FPlatformTime::Seconds()>=End) break;
    }
}
int32 ACityView::LiveCells() const { return Data?Data->Active:0; }
